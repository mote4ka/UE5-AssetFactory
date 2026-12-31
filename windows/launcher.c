/* Unicode console entry point for the adjacent, isolated CPython runtime. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <wchar.h>

typedef int (__cdecl *PythonMain)(int, wchar_t **);

int wmain(int argc, wchar_t **argv) {
    wchar_t path[32768];
    const wchar_t suffix[] = L"\\python\\python313.dll";
    DWORD size = GetModuleFileNameW(NULL, path, ARRAYSIZE(path));
    if (!size || size >= ARRAYSIZE(path)) return 1;
    wchar_t *slash = wcsrchr(path, L'\\');
    if (!slash || (size_t)(slash - path) + ARRAYSIZE(suffix) > ARRAYSIZE(path)) return 1;
    wcscpy(slash, suffix);
    HMODULE py = LoadLibraryExW(path, NULL,
        LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_SYSTEM32);
    PythonMain run = py ? (PythonMain)(void *)GetProcAddress(py, "Py_Main") : NULL;
    if (!run) {
        fwprintf(stderr, L"Cannot load %ls (Windows error %lu). Extract the entire ZIP.\n",
                 path, GetLastError());
        return 1;
    }

    /* Forward the original wide arguments without concatenating a command line. */
    wchar_t *prefix[] = {argv[0], L"-I", L"-B", L"-X", L"utf8", L"-m", L"windows.portable"};
    const int n = (int)ARRAYSIZE(prefix);
    wchar_t **args = calloc(n + argc, sizeof(*args));
    if (!args) return 1;
    for (int i = 0; i < n; ++i) args[i] = prefix[i];
    for (int i = 1; i < argc; ++i) args[n + i - 1] = argv[i];
    int status = run(n + argc - 1, args);
    free(args);
    return status;
}
