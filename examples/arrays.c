int arr_sum(int a, int b) {
    int xs[4];
    xs[0] = a;
    xs[1] = b;
    xs[2] = a + b;
    xs[3] = 2;
    int s = 0;
    for (int i = 0; i < 4; i++) {
        s += xs[i];
    }
    return s;
}
