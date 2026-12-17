int check_null(int a) {
    int *p;
    int *q;
    p = 0;
    q = &a;
    if (p == 0) {
        return 1;
    }
    if (q != 0) {
        return 2;
    }
    return 3;
}
