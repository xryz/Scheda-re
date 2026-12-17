int first_over(int n) {
    int i = 0;
    while (i < 100) {
        if (i >= n) {
            break;
        }
        i++;
    }
    return i;
}
