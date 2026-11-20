#define _POSIX_C_SOURCE 200809L

#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

enum { MAX_RELEASE = 255, MAX_PROC_LINE = 1024 * 1024 };

static char *proc_path(const char *root, const char *name)
{
    size_t root_len = strlen(root);
    size_t name_len = strlen(name);
    if (root_len > SIZE_MAX - name_len - 2) {
        errno = ENAMETOOLONG;
        return NULL;
    }
    char *path = malloc(root_len + name_len + 2);
    if (path != NULL) {
        memcpy(path, root, root_len);
        path[root_len] = '/';
        memcpy(path + root_len + 1, name, name_len + 1);
    }
    return path;
}

static int read_value(const char *root, const char *name, char **value)
{
    char *path = proc_path(root, name);
    if (path == NULL) {
        perror("Не удалось подготовить путь");
        return -1;
    }
    FILE *file = fopen(path, "r");
    if (file == NULL) {
        fprintf(stderr, "Не удалось открыть %s: %s\n", path, strerror(errno));
        free(path);
        return -1;
    }
    size_t capacity = 0;
    ssize_t length = getline(value, &capacity, file);
    int result = 0;
    if (length <= 0 || length > MAX_PROC_LINE ||
        (length > 0 && memchr(*value, '\0', (size_t)length) != NULL)) {
        fprintf(stderr, "Некорректные данные в %s\n", path);
        result = -1;
    } else {
        int extra = fgetc(file);
        if (extra != EOF || ferror(file)) {
            fprintf(stderr, "Некорректное число строк или ошибка чтения %s\n", path);
            result = -1;
        }
    }
    if (fclose(file) != 0) {
        fprintf(stderr, "Ошибка закрытия %s: %s\n", path, strerror(errno));
        result = -1;
    }
    free(path);
    return result;
}

static bool only_space(const char *text)
{
    while (*text != '\0') {
        if (!isspace((unsigned char)*text++)) {
            return false;
        }
    }
    return true;
}

static int read_release(const char *root, char **release)
{
    if (read_value(root, "sys/kernel/osrelease", release) != 0) {
        return -1;
    }
    size_t length = strcspn(*release, "\r\n");
    if (length == 0 || length > MAX_RELEASE || !only_space(*release + length)) {
        fprintf(stderr, "Некорректная версия ядра\n");
        return -1;
    }
    for (size_t index = 0; index < length; ++index) {
        unsigned char ch = (unsigned char)(*release)[index];
        if (isspace(ch) || iscntrl(ch)) {
            fprintf(stderr, "Некорректная версия ядра\n");
            return -1;
        }
    }
    (*release)[length] = '\0';
    return 0;
}

static int read_uptime(const char *root, double *uptime)
{
    char *text = NULL;
    if (read_value(root, "uptime", &text) != 0) {
        free(text);
        return -1;
    }
    char *end = NULL;
    errno = 0;
    double seconds = strtod(text, &end);
    bool valid = end != text && errno == 0 && isfinite(seconds) && seconds >= 0.0;
    char *idle_start = end;
    if (valid && *idle_start != '\0' && isspace((unsigned char)*idle_start)) {
        errno = 0;
        double idle = strtod(idle_start, &end);
        valid = end != idle_start && errno == 0 && isfinite(idle) && idle >= 0.0 &&
                only_space(end);
    } else {
        valid = false;
    }
    free(text);
    if (!valid) {
        fprintf(stderr, "Некорректные данные времени работы\n");
        return -1;
    }
    *uptime = seconds;
    return 0;
}

static bool numeric_name(const char *name)
{
    if (*name == '\0') {
        return false;
    }
    for (; *name != '\0'; ++name) {
        if (*name < '0' || *name > '9') {
            return false;
        }
    }
    return true;
}

static int count_processes(const char *root, size_t *count)
{
    DIR *directory = opendir(root);
    if (directory == NULL) {
        fprintf(stderr, "Не удалось открыть %s: %s\n", root, strerror(errno));
        return -1;
    }
    *count = 0;
    int result = 0;
    for (;;) {
        errno = 0;
        struct dirent *entry = readdir(directory);
        if (entry == NULL) {
            if (errno != 0) {
                perror("Ошибка чтения каталога процессов");
                result = -1;
            }
            break;
        }
        if (!numeric_name(entry->d_name)) {
            continue;
        }
        struct stat info;
        if (fstatat(dirfd(directory), entry->d_name, &info, AT_SYMLINK_NOFOLLOW) != 0) {
            /* A process can exit between readdir() and fstatat(). */
            if (errno == ENOENT || errno == ESRCH) {
                continue;
            }
            perror("Не удалось проверить каталог процесса");
            result = -1;
            break;
        }
        if (S_ISDIR(info.st_mode)) {
            if (*count == SIZE_MAX) {
                fprintf(stderr, "Переполнение счётчика процессов\n");
                result = -1;
                break;
            }
            ++*count;
        }
    }
    if (closedir(directory) != 0) {
        perror("Ошибка закрытия каталога процессов");
        result = -1;
    }
    return result;
}

static int decode_field(char *field, bool literal_backslashes)
{
    char *output = field;
    while (*field != '\0') {
        if (*field != '\\') {
            *output++ = *field++;
            continue;
        }
        /* Some filesystem drivers expose literal backslashes in mount options. */
        if (literal_backslashes &&
            (!(field[1] >= '0' && field[1] <= '7') ||
             !(field[2] >= '0' && field[2] <= '7') ||
             !(field[3] >= '0' && field[3] <= '7'))) {
            *output++ = *field++;
            continue;
        }
        ++field;
        unsigned value = 0;
        for (unsigned index = 0; index < 3; ++index) {
            if (*field < '0' || *field > '7') {
                return -1;
            }
            value = value * 8 + (unsigned)(*field++ - '0');
        }
        if (value == 0 || value > 255) {
            return -1;
        }
        *output++ = (char)value;
    }
    *output = '\0';
    return 0;
}

static void print_field(const char *field)
{
    for (; *field != '\0'; ++field) {
        unsigned char ch = (unsigned char)*field;
        if (ch == '\\') {
            fputs("\\\\", stdout);
        } else if (ch == '\n') {
            fputs("\\n", stdout);
        } else if (ch == '\t') {
            fputs("\\t", stdout);
        } else if (iscntrl(ch)) {
            printf("\\x%02x", (unsigned)ch);
        } else {
            putchar(ch);
        }
    }
}

static int print_mounts(const char *root)
{
    char *path = proc_path(root, "mounts");
    if (path == NULL) {
        perror("Не удалось подготовить путь mounts");
        return -1;
    }
    FILE *file = fopen(path, "r");
    if (file == NULL) {
        fprintf(stderr, "Не удалось открыть %s: %s\n", path, strerror(errno));
        free(path);
        return -1;
    }
    free(path);
    char *line = NULL;
    size_t capacity = 0;
    size_t line_number = 0;
    size_t records = 0;
    int result = 0;
    ssize_t length;
    while ((length = getline(&line, &capacity, file)) >= 0) {
        ++line_number;
        if (length > MAX_PROC_LINE || memchr(line, '\0', (size_t)length) != NULL) {
            result = -1;
            break;
        }
        char *fields[6];
        char *save = NULL;
        char *token = strtok_r(line, " \t\r\n", &save);
        if (token == NULL) {
            continue;
        }
        size_t count = 0;
        while (token != NULL && count < 6) {
            fields[count++] = token;
            token = strtok_r(NULL, " \t\r\n", &save);
        }
        if (count != 6 || token != NULL || !numeric_name(fields[4]) ||
            !numeric_name(fields[5])) {
            result = -1;
            break;
        }
        for (size_t index = 0; index < 4; ++index) {
            if (decode_field(fields[index], index == 3) != 0) {
                result = -1;
                break;
            }
        }
        if (result != 0) {
            break;
        }
        print_field(fields[0]);
        fputs(" -> ", stdout);
        print_field(fields[1]);
        fputs(" (", stdout);
        print_field(fields[2]);
        fputs("; ", stdout);
        print_field(fields[3]);
        fputs(")\n", stdout);
        ++records;
    }
    if (ferror(file)) {
        perror("Ошибка чтения mounts");
        result = -1;
    } else if (result != 0) {
        fprintf(stderr, "Некорректная строка mounts: %zu\n", line_number);
    } else if (records == 0) {
        fprintf(stderr, "В mounts нет записей о файловых системах\n");
        result = -1;
    }
    free(line);
    if (fclose(file) != 0) {
        perror("Ошибка закрытия mounts");
        result = -1;
    }
    return result;
}

int main(int argc, char **argv)
{
    const char *root = "/proc";
    if (argc == 2 && strcmp(argv[1], "--help") == 0) {
        puts("Использование: kernel-info [--proc-root КАТАЛОГ]");
        return EXIT_SUCCESS;
    }
    if (argc == 3 && strcmp(argv[1], "--proc-root") == 0 && argv[2][0] != '\0') {
        root = argv[2];
    } else if (argc != 1) {
        fprintf(stderr, "Использование: kernel-info [--proc-root КАТАЛОГ]\n");
        return EXIT_FAILURE;
    }

    char *release = NULL;
    double uptime = 0.0;
    size_t processes = 0;
    if (read_release(root, &release) != 0 || read_uptime(root, &uptime) != 0 ||
        count_processes(root, &processes) != 0) {
        free(release);
        return EXIT_FAILURE;
    }
    printf("Версия ядра: %s\n", release);
    printf("Время работы: %.2f с\n", uptime);
    printf("Процессов (снимок /proc): %zu\n", processes);
    puts("Смонтированные файловые системы:");
    free(release);
    if (print_mounts(root) != 0 || fflush(stdout) != 0 || ferror(stdout)) {
        return EXIT_FAILURE;
    }
    return EXIT_SUCCESS;
}
