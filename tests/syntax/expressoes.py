a, b = 7, 3
print(a + b * 2 - 1, a / b, a // b, a % b, a ** b, a @ b if False else 0)
print(a & b, a | b, a ^ b, ~a, a << 1, a >> 1, -a, +b, not a)
print(1 < b <= 3 and a != 2 or a == 9, a is b, a is not b, a in [1], a not in [1], a >= b, a > b)
texto = f"{a!r:>{b}}|{a / 2:5}|{b=}"
print(texto, texto[1:3], texto[::2], [1, 2, 3][-1], 2j, b"x", ..., None)
print(*[1, 2], sep="-")
