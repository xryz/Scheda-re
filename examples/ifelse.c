int clamp(int a) {
    if (a < 0) {
        return 0;
    } else {
        if (a > 100) {
            return 100;
        }
        return a;
    }
}
