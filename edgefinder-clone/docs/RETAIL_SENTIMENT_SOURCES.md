# Retail Sentiment — fontes candidatas e engenharia reversa

Data da investigação: 2026-10-02. Objetivo: identificar a fonte dos números da
página `a1trading.com/retail-sentiment` (print `prints/NEW prints/Retail.png`)
para decidir se o clone pode minerá-la em vez de Myfxbook/FXSSI.

## 1. Números de referência (print A1, long% / short%)

| Ativo (rótulo A1) | Long | Short |
|---|---|---|
| UK100 | 98,13% | 1,87% |
| GOLD | 90,91% | 9,09% |
| NASDAQ | 90,35% | 9,65% |
| NZDUSD | 89% | 11% |
| Ethereum | 85% | 15% |
| BITCOIN | 79,97% | 20,03% |
| EURO | 77,08% | 22,92% |
| GB-POUND | 75% | 25% |
| AUDUSD | 71% | 29% |
| US10T | 51,46% | 48,54% |
| JP-YEN | 51% | 49% |
| USDJPY | 49% | 51% |
| DOW | ~39% | ~61% |
| NIKKEI | 20,95% | 79,05% |
| USOIL | ~8–12% | ~88–92% |
| US-DOLLAR | 7,28% | 92,72% |

Cabeçalho do print: *"Source: AI EdgeFinder"* (agregação proprietária — ver §5).

## 2. Teste de match (02/10/2026, ao vivo)

| Ativo | Print long | Myfxbook (conta própria) | FXSSI | Match? |
|---|---|---|---|---|
| GOLD | 90,91 | 57/43 | ~58–69 | NÃO |
| NASDAQ | 90,35 | 98/2 | — (sem índices) | NÃO |
| NZDUSD | 89 | 94/6 | — | próximo (5pp), insuficiente |
| AUDUSD | 71 | 83/17 | — | NÃO |
| DOW | ~39 | US30 64/36 | — | NÃO (quase invertido) |
| BITCOIN | 79,97 | 43/57 | — | NÃO (invertido) |
| USDJPY | 49/51 | 51/49 | — | único ~coincidente (2pp) |

Conclusão: **nem Myfxbook nem FXSSI são a fonte**.

## 3. Fontes eliminadas (com motivo)

| Fonte | Resultado do teste | Motivo da eliminação |
|---|---|---|
| Myfxbook community outlook | testado ao vivo | números não batem (GOLD 57 vs 90,91; BTC invertido) |
| FXSSI current ratio | testado ao vivo | só 16 símbolos (sem índices/commodities do print); números distantes |
| Dukascopy SWFX | HTTP 403 | + estrutural: só FX + ouro/prata, sem UK100/NASDAQ/NIKKEI/USOIL |
| DailyFX / IG | HTTP 403 em todas as rotas; API exige key paga | não verificável sem custo |
| FOREX.com / City Index | HTTP 403 (PerimeterX) | não verificável sem browser automatizado pesado |
| A1 direto (a1trading.com) | Cloudflare 403 no HTTP | só Chrome headless passa; dados em iframes Looker Studio (sem DOM, sem API pública) |

## 4. Por que a A1 não é minerável de forma sólida

1. HTTP direto bloqueado (Cloudflare, até `robots.txt` nega).
2. Os dados vivem em 2 iframes Google Looker Studio (`lookerstudio.google.com/embed/reporting/cfd37bd1…` e `33b34625…`) — DOM sem números; extração exigiria reverter o protocolo batch interno do Google ou OCR de screenshots.
3. Ambas as vias quebram no primeiro deploy deles e operam em zona cinzenta de ToS.
4. Os dados dali são quase certamente o mesmo community outlook do Myfxbook, já possuído com credencial válida.

## 5. Hipóteses restantes (ordenadas)

1. **Blend proprietário A1** ("Source: AI EdgeFinder" no próprio print; precisão de 2 casas sugere cálculo sobre contagens). Irreproduzível de fora por desenho — hipótese mais provável.
2. **IG Client Sentiment** — o set de instrumentos bate (UK 100, Gold, US Tech 100, cestas de USD/JPY, T-Note 10y). Verificação exige API key paga. Única verificação restante que faz sentido se a fidelidade for mandatória.
3. **Book de corretora específica** — topo comprado em ouro/índices + vendido em dólar/óleo tem cara de livro varejista agregado.

## 6. Decisão operacional (vigente)

Manter Myfxbook (com credencial) + FXSSI como fontes primárias auditáveis;
options book como fallback para símbolos sem retail; `missing` honesto onde não
há multidão (placeholders `0/0` e `100/0` do Myfxbook são descartados, nunca voto).
Não perseguir a A1 (ver §4). Reabrir este arquivo se: (a) surgir key da IG;
(b) o blend da A1 for documentado; (c) divergência print×clone em crowd
ultrapassar 1 ponto de score por mais de 3 dias seguidos.

---

## 7. Atualização 2026-10-02 — pesquisa de fontes (Alan)

### 7.1 Descoberta principal: A1 EdgeFinder é o próprio print

O dashboard público `a1trading.com/retail-sentiment` mostra **os mesmos números**
do print (GOLD 90.92, DOW 39, NASDAQ 90, DXY 7.28, NIKKEI 20.95, USOIL ~8–12).
Ou seja, o print **é um screenshot do dashboard A1**, não um blend externo.
O Cloudflare 403 + iframes Looker Studio impedem scraping direto.

### 7.2 IG Client Sentiment — cobertura total (16/16 instrumentos)

O sentiment da IG cobre **96 mercados** (lista oficial Excel Price Feed):
UK100 ✅ (FTSE100), GOLD ✅, NASDAQ ✅ (USTECH100), NZDUSD ✅, ETH ✅,
BTC ✅, EURUSD ✅, GBPUSD ✅, AUDUSD ✅, US10T ✅ (10YRTND — única fonte),
USDJPY ✅, DOW ✅ (US30), NIKKEI ❌ (OANDA cobre), USOIL ✅ (WTI/UKOIL),
DXY/US-DOLLAR ✅.

Acesso: conta demo/live IG + API REST documentada; ou dashboard web no deal ticket;
ou add-in Excel Price Feed (pago).

### 7.3 OANDA Client Sentiment — cobertura parcial (11/16)

GOLD ✅, NASDAQ ✅ (US Nas 100), NZDUSD ✅, ETH ✅, BTC ✅, EURUSD ✅,
GBPUSD ✅, AUDUSD ✅, USDJPY ✅, USOIL ✅ (WTI/Brent), DOW ✅? (US100 ✅).
Faltam: UK100, US10T, DXY, NIKKEI.

Gratuito, sem key, atualizado a cada 2h. Útil como verificação cruzada, não
como fonte primária.

### 7.4 CMC Markets

12.000+ instrumentos + client sentiment em cada um. Requer conta + key.
Não priorizar sem confirmação de cobertura NIKKEI/DXY/US10T.

### 7.6 IG Client Sentimento × print A1 (02/10/2026, números públicos IG)

Acesso obtido sem key (páginas deal ticket IG, não API).
Resultados **ao vivo** vs print:

| Ativo | Print long% | IG long% (público) | Δ |
|---|---|---|---|
| UK100 | 98.13 | 61 | **−37pp** |
| GOLD | 90.91 | 76 | −15pp |
| NASDAQ | 90.35 | 38 (62% short!) | **−52pp / invertido** |
| USOIL | ~10 | 82 | **−72pp / invertido** |
| DOW | 39 | 38 (62% short) | ≈ coincidência |
| DXY | 7.28 | 63 | **−56pp** |
| GBPUSD | 75 | — (não coletado) | ? |
| USDJPY | 49 | — | ? |

### 7.7 Conclusão da comparação

**IG NÃO é a fonte do print.** Só DOW é próximo (1pp), e isso pode ser
coincidência do momento. UK100, NASDAQ e USOIL estão invertidos vs print —
o print mostra long avassalador onde IG mostra short avassalador.
Isso invalida a hipótese §5.2.

Implicação operacional: voltar ao plano §6. O blend A1 continua não
minerável (Cloudflare + Looker Studio), mas agora está **descartado**
também como dados IG — nenhuma fonte pública conhecida replica os
números do print (GOLD 90.91, NASDAQ 90.35, DXY 7.28, USOIL 10%).
O print pode ser: (a) blend proprietário interno A1; (b) estatística
própria (contas A1); (c) dados comprados de agregador obscuro.

- **Curto prazo**: abrir conta demo IG + testar API de sentiment (cobertura 16/16).
  Se a key for paga, verificar se plano demo dá acesso ao sentiment endpoint.
- **Paralelo**: OANDA dashboard como fallback gratuito para os 11 que cobre.
- **Não abandonar Myfxbook** ainda — o print A1 pode ser blend proprietário
  que nenhum provedor externo replica (notar que OANDA e IG divergem entre si,
  e entre si vs print — o print pode ser estatístico, não de uma única corretora).
- **Próximo passo concreto**: registrar conta demo IG, testar endpoint de sentiment
  para os 16 instrumentos e comparar com o print ao vivo.
