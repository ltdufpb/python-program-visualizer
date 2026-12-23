import math
import os.path as caminho
from collections import Counter, deque
type Par[T] = tuple[T, T]
def primeiro[T: int, *Ts, **P](itens: list[T]) -> T:
    return itens[0]
class Caixa[T]:
    valor: T | None = None
print(math.floor(2.5), caminho.basename("a/b"), Counter("aab"), deque([1]), primeiro([4]), Par.__name__)
