struct Point { int x; int y; };
struct Point make_point(int a) {
    struct Point p;
    p.x = a;
    p.y = a * 2;
    return p;
}
