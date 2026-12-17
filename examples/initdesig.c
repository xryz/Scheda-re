struct Point { int x; int y; };
int f(int a) {
    struct Point p = { .y = a, .x = 3 };
    int xs[4] = { [2] = a, [0] = 1 };
    return p.x + p.y + xs[0] + xs[2] + xs[1] + xs[3];
}
