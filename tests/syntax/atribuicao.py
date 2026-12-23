a = 10
b = a
a = 1000 + 1
c, *resto = 1, 2, 3
x = y = [1]
x += [2]
total: int = 5
total -= 2
aviso: str
if (n := total * 2) > 4:
    print(n, x is y)
primeiro, *_ = [*resto, *x]
juntos = {**{"a": 1}, "b": 2}
del b, juntos["a"]
print(c, resto, primeiro, juntos)
