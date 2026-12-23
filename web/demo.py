def soma(notas):
    total = 0
    for nota in notas:
        total = total + nota
    return total
notas = [7, 9]
notas.append(int(input("Nota: ")))
print("Soma:", soma(notas))
