int skip_three(int n) {
    int i = 0;
    int sum = 0;
    while (i < n) {
        if (i == 3) {
            i++;
            continue;
        }
        sum += i;
        i++;
    }
    return sum;
}
