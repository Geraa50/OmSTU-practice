/* Учебная копия kernel-info.c.
 * Отличается от решения только поясняющими комментариями.
 * Не содержит команд записи EV3 или карты.
 * Для выполнения используется та же сборка C11 и те же входные данные.
 */

/* Открываем объявления POSIX.1-2008: getline, dirfd, fstatat и strtok_r. Это настройка заголовков, а не команда для ядра. */
#define _POSIX_C_SOURCE 200809L

/* Заголовки объявляют функции и типы. Они не копируют сюда всю библиотеку. ctype: проверка символов; dirent: обход каталогов. */
#include <ctype.h>
#include <dirent.h>
/* errno хранит код последней ошибки библиотечной операции; fcntl задаёт флаги fstatat. */
#include <errno.h>
#include <fcntl.h>
/* isfinite отличает обычное число от NaN и бесконечности. bool даёт понятные true/false. */
#include <math.h>
#include <stdbool.h>
/* SIZE_MAX нужен для защиты арифметики размеров; stdio предоставляет FILE, getline, printf. */
#include <stdint.h>
#include <stdio.h>
/* malloc/free управляют памятью; strtod разбирает число; EXIT_* задают код завершения. */
#include <stdlib.h>
/* Работа со строками и байтами. stat проверяет тип файла; unistd содержит POSIX-объявления. */
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

/* Именованные пределы: версия до 255 байт, строка proc до 1 МиБ. Слишком большие данные считаем ошибкой, а не обрезаем молча. */
enum { MAX_RELEASE = 255, MAX_PROC_LINE = 1024 * 1024 };

/* Функция возвращает новую строку root/name. static ограничивает видимость этим C-файлом; char * означает адрес строки. Вызывающий обязан free. */
static char *proc_path(const char *root, const char *name)
{
    /* size_t хранит размер объекта. strlen не считает завершающий нулевой байт. */
    size_t root_len = strlen(root);
    size_t name_len = strlen(name);
    /* Проверяем сумму ДО сложения, чтобы переполнение не привело к слишком маленькому выделению памяти. */
    if (root_len > SIZE_MAX - name_len - 2) {
        errno = ENAMETOOLONG;
        return NULL;
    }
    /* Нужны байты обоих имён, один / и один нулевой байт. malloc может вернуть NULL: память недоступна. */
    char *path = malloc(root_len + name_len + 2);
    if (path != NULL) {
        /* Копируем root, затем вставляем /, затем name вместе с завершающим нулём. Исходные строки не меняем. */
        memcpy(path, root, root_len);
        path[root_len] = '/';
        memcpy(path + root_len + 1, name, name_len + 1);
    }
    return path;
}

/* Общий код чтения однострочных proc-файлов. Возвращает 0 при успехе и -1 при ошибке. char ** позволяет вернуть адрес выделенной строки. */
static int read_value(const char *root, const char *name, char **value)
{
    char *path = proc_path(root, name);
    if (path == NULL) {
        perror("Не удалось подготовить путь");
        return -1;
    }
    /* Режим r открывает только для чтения. FILE * хранит состояние потока; запись на накопитель здесь не запрашивается. */
    FILE *file = fopen(path, "r");
    /* При неудаче показываем путь и текст errno. free освобождает только нашу строку пути, а не файл на диске. */
    if (file == NULL) {
        fprintf(stderr, "Не удалось открыть %s: %s\n", path, strerror(errno));
        free(path);
        return -1;
    }
    /* Начальная ёмкость буфера нулевая: getline самостоятельно выделит достаточную память. */
    size_t capacity = 0;
    /* getline получает адрес указателя и ёмкости; возвращает число прочитанных байт либо -1. ssize_t допускает отрицательное значение. */
    ssize_t length = getline(value, &capacity, file);
    int result = 0;
    /* Отвергаем пустой файл, чрезмерную строку и нулевой байт внутри данных. Иначе strlen могла бы скрыть хвост строки. */
    if (length <= 0 || length > MAX_PROC_LINE ||
        (length > 0 && memchr(*value, '\0', (size_t)length) != NULL)) {
        fprintf(stderr, "Некорректные данные в %s\n", path);
        result = -1;
    } else {
        /* После единственной строки не должно быть ещё данных. EOF означает конец; ferror отдельно отличает конец от ошибки ввода. */
        int extra = fgetc(file);
        if (extra != EOF || ferror(file)) {
            fprintf(stderr, "Некорректное число строк или ошибка чтения %s\n", path);
            result = -1;
        }
    }
    /* Даже закрытие проверяем. Во всех ветках освобождаем ресурсы; ошибка не превращается в успешный результат. */
    if (fclose(file) != 0) {
        fprintf(stderr, "Ошибка закрытия %s: %s\n", path, strerror(errno));
        result = -1;
    }
    free(path);
    return result;
}

/* Проверяем, что до конца строки остались только пробельные символы. Пустой хвост тоже допустим. */
static bool only_space(const char *text)
{
    while (*text != '\0') {
        /* Классификаторам ctype передают unsigned char. Постфикс ++ сдвигает указатель после чтения текущего символа. */
        if (!isspace((unsigned char)*text++)) {
            return false;
        }
    }
    return true;
}

/* Читаем версию именно того ядра, которое обслуживает этот proc. В обычном запуске root равен /proc. */
static int read_release(const char *root, char **release)
{
    if (read_value(root, "sys/kernel/osrelease", release) != 0) {
        return -1;
    }
    /* Находим первый перевод строки. Если его нет, получаем полную длину; завершающий перевод строки необязателен. */
    size_t length = strcspn(*release, "\r\n");
    if (length == 0 || length > MAX_RELEASE || !only_space(*release + length)) {
        fprintf(stderr, "Некорректная версия ядра\n");
        return -1;
    }
    /* В версии не должно быть пробелов или управляющих символов. Обходим каждый байт, не запуская команды из строки. */
    for (size_t index = 0; index < length; ++index) {
        unsigned char ch = (unsigned char)(*release)[index];
        if (isspace(ch) || iscntrl(ch)) {
            fprintf(stderr, "Некорректная версия ядра\n");
            return -1;
        }
    }
    /* Заменяем первый перевод строки нулём: printf увидит только версию. Это изменение буфера в RAM, не proc-файла. */
    (*release)[length] = '\0';
    return 0;
}

/* Читаем /proc/uptime: первое число есть время работы, второе — накопленное время простоя всех CPU. Второе может быть больше первого. */
static int read_uptime(const char *root, double *uptime)
{
    /* NULL сообщает getline, что своего буфера пока нет. После чтения его нужно освободить даже при ошибке разбора. */
    char *text = NULL;
    if (read_value(root, "uptime", &text) != 0) {
        /* Буфер чтения больше не нужен. free не удаляет файл и не освобождает чужую память. */
    free(text);
        return -1;
    }
    /* strtod запишет сюда адрес первого неразобранного символа. Так можно отличить число от мусора и проверить хвост. */
    char *end = NULL;
    /* Сбрасываем errno перед функцией, где прежнее значение иначе можно ошибочно принять за новую ошибку. */
    errno = 0;
    /* Разбираем число double. strtod может прочесть NaN/inf, поэтому ниже дополнительно проверяем isfinite. */
    double seconds = strtod(text, &end);
    /* Нужна хотя бы одна цифра, отсутствие переполнения, конечное и неотрицательное значение. && прекращает проверку при первой лжи. */
    bool valid = end != text && errno == 0 && isfinite(seconds) && seconds >= 0.0;
    /* Второе число отделяется пробелом. Пропавшее число или третий неожиданный аргумент означают ошибку данных. */
    char *idle_start = end;
    if (valid && *idle_start != '\0' && isspace((unsigned char)*idle_start)) {
        /* Сбрасываем errno перед функцией, где прежнее значение иначе можно ошибочно принять за новую ошибку. */
    errno = 0;
        double idle = strtod(idle_start, &end);
        valid = end != idle_start && errno == 0 && isfinite(idle) && idle >= 0.0 &&
                only_space(end);
    } else {
        valid = false;
    }
    /* Буфер чтения больше не нужен. free не удаляет файл и не освобождает чужую память. */
    free(text);
    if (!valid) {
        fprintf(stderr, "Некорректные данные времени работы\n");
        return -1;
    }
    *uptime = seconds;
    return 0;
}

/* Именем PID считаем непустую строку только из десятичных цифр. self, thread-self и sys не проходят проверку. */
static bool numeric_name(const char *name)
{
    if (*name == '\0') {
        return false;
    }
    /* Начальное выражение for опущено: указатель уже получен. Идём до завершающего нуля. */
    for (; *name != '\0'; ++name) {
        if (*name < '0' || *name > '9') {
            return false;
        }
    }
    return true;
}

/* Считаем каталоги PID только на верхнем уровне proc. Внутрь PID/task не заходим: там были бы отдельные потоки. */
static int count_processes(const char *root, size_t *count)
{
    /* Открываем поток записей каталога. Это отдельный тип от FILE: opendir/readdir/closedir работают с каталогами. */
    DIR *directory = opendir(root);
    if (directory == NULL) {
        fprintf(stderr, "Не удалось открыть %s: %s\n", root, strerror(errno));
        return -1;
    }
    /* Записываем начальное значение по адресу, переданному вызывающим. Локальный указатель и сам счётчик — разные объекты. */
    *count = 0;
    int result = 0;
    /* Цикл без условия выполняется до break. Перед каждым readdir сбрасываем errno для различения конца и ошибки. */
    for (;;) {
        /* Сбрасываем errno перед функцией, где прежнее значение иначе можно ошибочно принять за новую ошибку. */
    errno = 0;
        /* readdir возвращает очередное имя. NULL означает конец либо ошибку; errno помогает различить эти случаи. */
        struct dirent *entry = readdir(directory);
        if (entry == NULL) {
            if (errno != 0) {
                perror("Ошибка чтения каталога процессов");
                result = -1;
            }
            break;
        }
        /* Ненужные имена пропускаем через continue: начинаем следующую итерацию без выполнения оставшегося тела. */
        if (!numeric_name(entry->d_name)) {
            continue;
        }
        /* Структура stat получает сведения об объекте. По одному имени нельзя узнать, каталог это, файл или ссылка. */
        struct stat info;
        /* Проверяем относительно уже открытого каталога. NOFOLLOW не разрешает цифровой symlink посчитать отдельным процессом. */
        if (fstatat(dirfd(directory), entry->d_name, &info, AT_SYMLINK_NOFOLLOW) != 0) {
            /* A process can exit between readdir() and fstatat(). */
            /* Процесс мог закончиться между чтением имени и stat. Это нормальная гонка живой системы: исчезнувшую запись пропускаем. */
            if (errno == ENOENT || errno == ESRCH) {
                continue;
            }
            perror("Не удалось проверить каталог процесса");
            result = -1;
            break;
        }
        /* Учитываем только настоящий каталог. Цифровое имя обычного файла не увеличивает число процессов. */
        if (S_ISDIR(info.st_mode)) {
            if (*count == SIZE_MAX) {
                fprintf(stderr, "Переполнение счётчика процессов\n");
                result = -1;
                break;
            }
            /* Префикс ++ увеличивает значение счётчика по адресу. Обход proc не атомарен, поэтому это наблюдаемый снимок, а не вечная константа. */
            ++*count;
        }
    }
    /* Закрываем открытый каталог независимо от причины выхода из цикла. */
    if (closedir(directory) != 0) {
        perror("Ошибка закрытия каталога процессов");
        result = -1;
    }
    return result;
}

/* В proc/mounts пробел пути записан как \040, табуляция \011, перевод строки \012, обратная косая черта \134. Раскодируем в том же буфере. */
static int decode_field(char *field, bool literal_backslashes)
{
    /* Указатели чтения и записи сначала совпадают. Экранированная запись длиннее одного символа: запись не обгоняет чтение. */
    char *output = field;
    while (*field != '\0') {
        /* Обычный байт копируем без изменения. Здесь ++ сдвигает оба указателя после использования их старых значений. */
        if (*field != '\\') {
            *output++ = *field++;
            continue;
        }
        /* Some filesystem drivers expose literal backslashes in mount options. */
        /* Параметры некоторых драйверов, например 9p в WSL, содержат обычный C:\; без octal-экранирования. Для поля options такой слеш сохраняем. */
        if (literal_backslashes &&
            (!(field[1] >= '0' && field[1] <= '7') ||
             !(field[2] >= '0' && field[2] <= '7') ||
             !(field[3] >= '0' && field[3] <= '7'))) {
            *output++ = *field++;
            continue;
        }
        ++field;
        /* Последующие три восьмеричные цифры собираем как число: прежнее значение умножаем на 8 и прибавляем цифру. */
        unsigned value = 0;
        for (unsigned index = 0; index < 3; ++index) {
            if (*field < '0' || *field > '7') {
                return -1;
            }
            value = value * 8 + (unsigned)(*field++ - '0');
        }
        /* Нулевой байт оборвал бы C-строку, число больше 255 не помещается в байт. Такие данные отвергаем. */
        if (value == 0 || value > 255) {
            return -1;
        }
        *output++ = (char)value;
    }
    *output = '\0';
    return 0;
}

/* Выводим поле, сохраняя одну запись на одной строке. Встроенные управляющие символы показываем текстом \n, \t или \xNN. */
static void print_field(const char *field)
{
    for (; *field != '\0'; ++field) {
        /* Берём беззнаковое значение байта. Это важно для классификации и печати кода управляющего символа. */
        unsigned char ch = (unsigned char)*field;
        if (ch == '\\') {
            fputs("\\\\", stdout);
        } else if (ch == '\n') {
            fputs("\\n", stdout);
        } else if (ch == '\t') {
            fputs("\\t", stdout);
        } else if (iscntrl(ch)) {
            /* %02x показывает две шестнадцатеричные цифры. Содержимое пути не используется как строка формата. */
            printf("\\x%02x", (unsigned)ch);
        } else {
            putchar(ch);
        }
    }
}

/* Потоково разбираем таблицу mounts. Нет фиксированного числа строк: большая таблица читается полностью. */
static int print_mounts(const char *root)
{
    char *path = proc_path(root, "mounts");
    if (path == NULL) {
        perror("Не удалось подготовить путь mounts");
        return -1;
    }
    /* Режим r открывает только для чтения. FILE * хранит состояние потока; запись на накопитель здесь не запрашивается. */
    FILE *file = fopen(path, "r");
    /* При неудаче показываем путь и текст errno. free освобождает только нашу строку пути, а не файл на диске. */
    if (file == NULL) {
        fprintf(stderr, "Не удалось открыть %s: %s\n", path, strerror(errno));
        free(path);
        return -1;
    }
    free(path);
    /* getline будет переиспользовать один буфер между строками, а не хранить весь список монтирований в памяти. */
    char *line = NULL;
    /* Начальная ёмкость буфера нулевая: getline самостоятельно выделит достаточную память. */
    size_t capacity = 0;
    size_t line_number = 0;
    size_t records = 0;
    int result = 0;
    ssize_t length;
    /* Читаем до конца файла. Каждой строке соответствует одна запись с шестью полями. */
    while ((length = getline(&line, &capacity, file)) >= 0) {
        ++line_number;
        if (length > MAX_PROC_LINE || memchr(line, '\0', (size_t)length) != NULL) {
            result = -1;
            break;
        }
        /* Массив хранит шесть адресов внутри строки: источник, точка, тип, параметры, dump, pass. Отдельные копии не создаём. */
        char *fields[6];
        char *save = NULL;
        /* strtok_r заменяет разделители нулями, возвращая адреса полей. \040 не является буквальным пробелом и остаётся внутри поля. */
        char *token = strtok_r(line, " \t\r\n", &save);
        /* Полностью пустые строки пропускаем, но таблица без единой записи считается ошибкой. */
        if (token == NULL) {
            continue;
        }
        size_t count = 0;
        /* Собираем не более шести полей, затем проверяем, что лишнего седьмого поля нет. */
        while (token != NULL && count < 6) {
            fields[count++] = token;
            token = strtok_r(NULL, " \t\r\n", &save);
        }
        /* Строка должна иметь ровно шесть полей, а последние два содержать цифры. При ошибке не додумываем недостающие данные. */
        if (count != 6 || token != NULL || !numeric_name(fields[4]) ||
            !numeric_name(fields[5])) {
            result = -1;
            break;
        }
        /* Первые четыре поля нужны для вывода. Параметры имеют особый допуск для обычных слешей драйвера; пути — строгий разбор. */
        for (size_t index = 0; index < 4; ++index) {
            if (decode_field(fields[index], index == 3) != 0) {
                result = -1;
                break;
            }
        }
        if (result != 0) {
            break;
        }
        /* Печатаем источник, точку монтирования, тип и параметры в фиксированном формате. Количество полей и порядок определены кодом. */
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
    /* После цикла EOF сам по себе не ошибка. ferror показывает настоящий сбой чтения. */
    if (ferror(file)) {
        perror("Ошибка чтения mounts");
        result = -1;
    } else if (result != 0) {
        fprintf(stderr, "Некорректная строка mounts: %zu\n", line_number);
    /* Пустая таблица не выдаётся за нормальные данные работающего Linux. */
    } else if (records == 0) {
        fprintf(stderr, "В mounts нет записей о файловых системах\n");
        result = -1;
    }
    free(line);
    /* Даже закрытие проверяем. Во всех ветках освобождаем ресурсы; ошибка не превращается в успешный результат. */
    if (fclose(file) != 0) {
        perror("Ошибка закрытия mounts");
        result = -1;
    }
    return result;
}

/* Точка входа. argc содержит число аргументов вместе с именем программы; argv — адреса строк аргументов. */
int main(int argc, char **argv)
{
    /* По умолчанию читаем реальную виртуальную файловую систему Linux. const запрещает менять символы строки через этот указатель. */
    const char *root = "/proc";
    /* Отдельный режим справки. strcmp возвращает ноль при равенстве строк, а не true. */
    if (argc == 2 && strcmp(argv[1], "--help") == 0) {
        puts("Использование: kernel-info [--proc-root КАТАЛОГ]");
        /* Нулевой код сообщает оболочке об успехе. EXIT_FAILURE в ветках выше сообщает об ошибке. */
    return EXIT_SUCCESS;
    }
    /* Тестовый режим принимает подготовленный каталог вместо proc. Он нужен для повторяемых проверок ошибок и обеих копий кода. */
    if (argc == 3 && strcmp(argv[1], "--proc-root") == 0 && argv[2][0] != '\0') {
        root = argv[2];
    /* Любые неожиданные аргументы дают ошибку. Без аргументов используем обычный режим. */
    } else if (argc != 1) {
        fprintf(stderr, "Использование: kernel-info [--proc-root КАТАЛОГ]\n");
        return EXIT_FAILURE;
    }

    /* Начальные значения упрощают безопасную обработку ошибок: free(NULL) разрешён. */
    char *release = NULL;
    double uptime = 0.0;
    size_t processes = 0;
    /* Вызовы последовательно собирают данные. || прекращает вычисление при первой ошибке: не выдаём неверную версию или uptime. */
    if (read_release(root, &release) != 0 || read_uptime(root, &uptime) != 0 ||
        count_processes(root, &processes) != 0) {
        free(release);
        return EXIT_FAILURE;
    }
    /* Формат %s означает строку, %.2f — число с двумя знаками после точки, %zu — size_t. \n завершает строку. */
    printf("Версия ядра: %s\n", release);
    printf("Время работы: %.2f с\n", uptime);
    printf("Процессов (снимок /proc): %zu\n", processes);
    puts("Смонтированные файловые системы:");
    free(release);
    /* Ошибки разбора или вывода означают ненулевой код завершения. fflush проверяет также фактическую передачу буфера стандартного вывода. */
    if (print_mounts(root) != 0 || fflush(stdout) != 0 || ferror(stdout)) {
        return EXIT_FAILURE;
    }
    /* Нулевой код сообщает оболочке об успехе. EXIT_FAILURE в ветках выше сообщает об ошибке. */
    return EXIT_SUCCESS;
}
