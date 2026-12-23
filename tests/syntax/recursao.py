def fatorial(n):
    if n <= 1:
        return 1
    return n * fatorial(n - 1)
def par(n):
    return True if n == 0 else impar(n - 1)
def impar(n):
    return False if n == 0 else par(n - 1)
print(fatorial(6), par(3))
