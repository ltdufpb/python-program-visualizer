class Conta:
    taxa = 2
    def __init__(self, dono):
        self.dono = dono
        self.saldo = 0
    @property
    def resumo(self):
        return f"{self.dono}: {self.saldo}"
    def depositar(self, valor):
        self.saldo += valor
        return self
    def __repr__(self):
        print("repr chamado")
        return "Conta"
class Especial(Conta):
    __slots__ = ("limite",)
    def __init__(self, dono, limite):
        super().__init__(dono)
        self.limite = limite
        self.__segredo = 1
conta = Especial("Ana", 100)
conta.depositar(50).depositar(5)
conta.dono = "Bia"
print(conta.resumo, conta.limite, conta.taxa)
