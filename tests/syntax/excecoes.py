class MeuErro(Exception):
    pass
def dividir(a, b):
    try:
        return a / b
    finally:
        print("finally")
try:
    dividir(1, 0)
except ZeroDivisionError as erro:
    print("erro:", erro)
except (TypeError, ValueError):
    print("nunca")
else:
    print("nunca")
try:
    try:
        raise MeuErro("falha") from None
    except MeuErro:
        raise
except Exception as erro:
    print(type(erro).__name__)
try:
    raise ExceptionGroup("grupo", [ValueError(1), TypeError(2)])
except* ValueError as grupo:
    print(len(grupo.exceptions))
except* TypeError:
    print("tipo")
try:
    assert 1 == 2, "mensagem"
except AssertionError as erro:
    print(erro)
assert True
