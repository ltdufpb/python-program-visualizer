import asyncio
def contar(limite):
    n = 0
    while n < limite:
        recebido = yield n
        n += recebido or 1
    return "fim"
def delegar():
    resultado = yield from contar(2)
    print(resultado)
gerador = contar(3)
print(next(gerador), gerador.send(2))
gerador.close()
for valor in delegar():
    print(valor)
class Recurso:
    async def __aenter__(self):
        return self
    async def __aexit__(self, *erro):
        await asyncio.sleep(0)
async def produzir():
    for n in range(2):
        yield n
        await asyncio.sleep(0)
async def tarefa(nome):
    async with Recurso():
        async for n in produzir():
            print(nome, n)
    return [n async for n in produzir()]
async def principal():
    return await asyncio.gather(tarefa("a"), tarefa("b"))
print(asyncio.run(principal()))
