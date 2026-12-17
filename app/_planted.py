"""PLANTED for the B5 5b gate (#92, #77): one violation per rule. Never merge this file."""

from tests.conftest import TEST_USER


def too_many_args(a, b, c, d, e, f):
    return a, b, c, d, e, f, TEST_USER


def too_complex(x):
    if x == 0:
        return 0
    if x == 1:
        return 1
    if x == 2:
        return 2
    if x == 3:
        return 3
    if x == 4:
        return 4
    if x == 5:
        return 5
    if x == 6:
        return 6
    if x == 7:
        return 7
    if x == 8:
        return 8
    if x == 9:
        return 9
    return -1


def too_many_statements():
    s = 0
    s += 1
    s += 2
    s += 3
    s += 4
    s += 5
    s += 6
    s += 7
    s += 8
    s += 9
    s += 10
    s += 11
    s += 12
    s += 13
    s += 14
    s += 15
    s += 16
    s += 17
    s += 18
    s += 19
    s += 20
    s += 21
    s += 22
    s += 23
    s += 24
    s += 25
    s += 26
    s += 27
    s += 28
    s += 29
    s += 30
    s += 31
    s += 32
    s += 33
    s += 34
    s += 35
    s += 36
    s += 37
    s += 38
    s += 39
    s += 40
    s += 41
    s += 42
    s += 43
    s += 44
    s += 45
    s += 46
    s += 47
    s += 48
    s += 49
    s += 50
    s += 51
    return s
