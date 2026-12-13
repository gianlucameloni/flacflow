#include "webview/webview.h"

#include <iostream>

int main(int argc, char **argv) {
    if (argc != 2) {
        return 2;
    }
    try {
        webview::webview window(false, nullptr);
        window.set_title("FlacFlow");
        window.set_size(1180, 780, WEBVIEW_HINT_NONE);
        window.navigate(argv[1]);
        window.run();
    } catch (const webview::exception &error) {
        std::cerr << "FlacFlow window: " << error.what() << '\n';
        return 1;
    }
    return 0;
}
