class Recurso:
    def __enter__(self):
        print("abre")
        return "aberto"
    def __exit__(self, tipo, erro, rastro):
        print("fecha")
        return True
with Recurso() as estado, Recurso():
    print(estado)
with Recurso():
    raise ValueError("engolido")
print("fim")
