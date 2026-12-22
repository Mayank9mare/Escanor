/*
 * Escanor.app's executable.
 *
 * macOS gives Screen Recording, Accessibility, Camera and Microphone to an
 * *app*, and only shows the camera/microphone prompt for an app bundle that
 * says why (Info.plist). This tiny launcher is that app: it starts Escanor
 * (Python) as its child, so the permissions belong to "Escanor" and to
 * nothing else on the Mac.
 *
 * What it runs is read from ~/.escanor/app-launch (one argument per line),
 * not baked in, so the app never needs rebuilding -- a rebuild changes an
 * ad-hoc signature, and macOS would forget the permissions you granted.
 * Output goes to ~/.escanor/logs/escanor-app.log. SIGTERM/SIGINT are passed on.
 */
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;
static pid_t child = 0;

static void forward(int sig) {
    if (child > 0) kill(child, sig);
}

int main(void) {
    const char *home = getenv("HOME");
    if (!home) return 64;
    char path[1024], logdir[1024], logpath[1100];
    snprintf(path, sizeof path, "%s/.escanor/app-launch", home);
    snprintf(logdir, sizeof logdir, "%s/.escanor/logs", home);
    snprintf(logpath, sizeof logpath, "%s/escanor-app.log", logdir);
    mkdir(logdir, 0700);
    int log = open(logpath, O_WRONLY | O_CREAT | O_APPEND, 0600);
    if (log >= 0) { dup2(log, 1); dup2(log, 2); close(log); }

    FILE *f = fopen(path, "r");
    if (!f) { fprintf(stderr, "escanor-app: %s missing (run `escanor app install`)\n", path); return 66; }
    static char lines[64][1024];
    char *argv[65];
    int argc = 0;
    while (argc < 64 && fgets(lines[argc], sizeof lines[argc], f)) {
        size_t n = strlen(lines[argc]);
        while (n && (lines[argc][n - 1] == '\n' || lines[argc][n - 1] == '\r')) lines[argc][--n] = 0;
        if (n == 0) continue;
        argv[argc] = lines[argc];
        argc++;
    }
    fclose(f);
    argv[argc] = NULL;
    if (argc == 0) { fprintf(stderr, "escanor-app: %s is empty\n", path); return 66; }

    signal(SIGTERM, forward);
    signal(SIGINT, forward);
    int rc = posix_spawn(&child, argv[0], NULL, NULL, argv, environ);
    if (rc != 0) { fprintf(stderr, "escanor-app: can't start %s: %s\n", argv[0], strerror(rc)); return 69; }
    int status = 0;
    while (waitpid(child, &status, 0) < 0 && errno == EINTR) {}
    return WIFEXITED(status) ? WEXITSTATUS(status) : 1;
}
