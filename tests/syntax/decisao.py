def classificar(valor):
    match valor:
        case 0:
            return "zero"
        case None | True:
            return "constante"
        case int(n) if n < 0:
            return "negativo"
        case [x, *outros]:
            return f"lista {x} {outros}"
        case {"id": codigo, **mais}:
            return f"dicionario {codigo} {mais}"
        case complex(real=r) as inteiro:
            return f"complexo {r} {inteiro}"
        case _:
            return "outro"
for valor in [0, None, -5, [1, 2], {"id": 7, "z": 1}, 2j, "a"]:
    if valor == 0:
        print("nulo")
    elif valor is None:
        pass
    else:
        print(classificar(valor))
match 5:
    case 6:
        print("nunca")
