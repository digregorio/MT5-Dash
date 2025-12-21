import MetaTrader5 as mt5
import time
import winsound

# Inicialização do MetaTrader 5
mt5.initialize()

goal = 220
sleep = 0
maior_saldo = -544.03
menor_saldo = 28000.86
maior_lucro = -79000
menor_lucro =  1000
delay = 0
start = 100

while True:
    # Obter informações da conta
    account_info = mt5.account_info()
    print(f"Saldo da conta: {account_info.equity}")  # Utilize account_info.balance ao invés de account_info.equity
    if account_info.equity / goal > 0.70 or account_info.equity < 100:
        sleep = 1
    else:
        sleep = 5
    time.sleep(sleep)

    if delay > start:
        if account_info.equity > maior_saldo or account_info.equity < menor_saldo:
            b = winsound.Beep(1000, 1000)

    if account_info.equity > maior_saldo:
        maior_saldo = account_info.equity
        print(f"NEW: Maior saldo: {maior_saldo}")
    else:
        print(f"Maior saldo: {maior_saldo}")

    if account_info.equity < menor_saldo:
        menor_saldo = account_info.equity
        print(f"NEW: Menor saldo: {menor_saldo}")
    else:
        print(f"Menor saldo: {menor_saldo}")

    if account_info.profit > maior_lucro:
        maior_lucro = account_info.profit
        print(f"NEW: Maior lucro: {maior_lucro}")
    elif account_info.profit < menor_lucro:
        menor_lucro = account_info.profit
        print(f"NEW: Menor lucro: {menor_lucro}")
    print(f"Lucro: {account_info.profit}")
    print(f"Maior lucro: {maior_lucro}")
    print(f"Menor lucro: {menor_lucro}")

    delay += 1
    print()
