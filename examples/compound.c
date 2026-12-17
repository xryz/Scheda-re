unsigned int mix(unsigned int a, unsigned int b) {
    a ^= b;
    a |= 3;
    a <<= 1;
    b >>= 1;
    a += b;
    return a;
}
