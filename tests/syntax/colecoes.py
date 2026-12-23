lista = [3, 1]
outra = lista
lista.append(2)
lista[0] = 9
matriz = [[0] * 2, [1, 1]]
matriz[1][0] = 5
estoque = {"p1": 10}
estoque["p2"] = 20
estoque["p1"] += 1
unicos = {1, 2} | {2, 3}
unicos.discard(1)
ponto = (1, "a")
lista.sort()
print(outra, matriz, estoque, unicos, ponto, len(lista))
