unsigned int mix(unsigned int a, unsigned int b) {
    return ((a << 3) ^ (b >> 2)) | (a & b);
}
