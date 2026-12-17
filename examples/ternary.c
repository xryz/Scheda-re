int clamp3(int a) {
    int m = (a > 100) ? 100 : ((a < 0) ? 0 : a);
    return m;
}
