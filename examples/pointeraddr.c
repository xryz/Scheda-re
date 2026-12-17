int via_param_addr(int a) {
    int *p = &a;
    *p = 5;
    return a;
}
