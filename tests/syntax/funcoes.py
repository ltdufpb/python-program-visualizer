"""Docstring do programa."""
from __future__ import annotations
contador = 0
def registrar(funcao):
    def envolvida(*args, **kwargs):
        global contador
        contador += 1
        return funcao(*args, **kwargs)
    return envolvida
@registrar
def soma(a, /, b: int = 2, *, c=3) -> int:
    """Soma tres numeros."""
    return a + b + c
def acumulador():
    total = 0
    def somar(valor):
        nonlocal total
        total += valor
        return total
    return somar
def nada():
    pass
acumular = acumulador()
acumular(5)
triplo = lambda n=1, *, m=0: n * 3 + m
print(soma(1), soma(1, c=1), acumular(2), triplo(4), nada(), contador)
print(sorted([3, 1, 2], key=lambda n: -n))
