# C types for colors.py when compiled, and hsv and vary for callers to cimport.
cimport cython
from libc cimport math

@cython.locals(i=int, f=double, p=double, q=double, u=double)
cpdef tuple hsv(double h, double s, double v)

@cython.locals(when=double, rads=double, y=double)
cpdef double vary(now, double start, double end, double period, double offset)
