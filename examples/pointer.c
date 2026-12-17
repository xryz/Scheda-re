int ptr_swap_sum(int a, int b) {
    int x = a;
    int y = b;
    int *p;
    int *q;
    p = &x;
    q = &y;
    *p = *p + *q;
    *q = 5;
    return x + y;
}
