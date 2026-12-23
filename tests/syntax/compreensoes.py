def dobro(n):
    return n * 2
quadrados = [n * n for n in range(4) if n % 2]
pares = {n: str(n) for n in (1, 2)}
letras = {letra for letra in "aba"}
tabela = [[linha * coluna for coluna in range(2)] for linha in range(2)]
combinacoes = [(a, b) for a in (1, 2) for b in (3, 4) if a + b > 4]
soma = sum(dobro(n) for n in range(3))
class Grade:
    lados = [2, 3]
    areas = [lado * lado for lado in lados]
print(quadrados, pares, sorted(letras), tabela, combinacoes, soma, Grade.areas)
