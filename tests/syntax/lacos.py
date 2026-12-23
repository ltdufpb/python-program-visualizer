i = 0
while i < 4:
    i += 1
    if i == 2:
        continue
    print(i)
else:
    print("fim do while")
while True:
    break
for letra in "abc":
    if letra == "b":
        break
else:
    print("nunca")
for i, par in enumerate([(1, 2), (3, 4)]): print(i, par)
for chave, valor in {"a": 1}.items():
    for n in range(2):
        print(chave, valor, n)
else:
    print("acabou")
for item in ("x",): print(item)
for item in {5}: print(item)
