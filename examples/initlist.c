struct Point { int x; int y; };
int sum_pt(int a) {
    struct Point p = {a, 2};
    int xs[3] = {1, 2, 3};
    return p.x + p.y + xs[0] + xs[1] + xs[2];
}
