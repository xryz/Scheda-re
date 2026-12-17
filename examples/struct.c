struct Point { int x; int y; };
int sum_fields(int a, int b) {
    struct Point p;
    p.x = a;
    p.y = b;
    p.x = p.x + 1;
    return p.x + p.y;
}
