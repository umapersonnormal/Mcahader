# Aurora Realism para Minecraft Bedrock Edition

> **Status:** gerado e validado estaticamente contra a documentação oficial da Microsoft. **Ainda não foi
> testado dentro do jogo** (este ambiente não roda Minecraft). Veja a seção "Testes" abaixo.

## O que foi verificado antes de converter

1. **O Bedrock não carrega shaders GLSL.** O renderizador do Bedrock (RenderDragon) só carrega os
   materiais compilados da Mojang (`.material.bin`). Shaderpacks do Java (Iris/OptiFine) não funcionam nele,
   nem renomeados.
   - Os "shaders" de Bedrock que circulam na internet dependem de injetores de terceiros que modificam o
     cliente, como BetterRenderDragon ou MaterialBinLoader. Esses injetores não são suportados oficialmente.
   - Também não podem ser distribuídos como `.mcpack`.
   - Por isso **não** foram usados.
2. **O caminho oficial é o Vibrant Visuals.** É o pipeline PBR deferred do próprio Bedrock: iluminação
   direcional, sombras, névoa volumétrica, raios de luz, reflexos SSR, água com ondas e cáusticas. Um resource
   pack com a capability `"pbr"` pode configurar:
   - o sol e a lua (cor e intensidade por hora do dia);
   - a atmosfera (Rayleigh/Mie, cores do céu);
   - a gradação de cor e o tone mapping;
   - a água (partículas, ondas, cáusticas);
   - a névoa volumétrica (densidade, coeficientes, fase Henyey-Greenstein);
   - as sombras, a cor das luzes de blocos e os materiais PBR (texture sets).
3. **O que foi conferido na documentação oficial e nos arquivos públicos da Mojang:**
   - Os esquemas e limites de cada arquivo, na documentação da Microsoft (MicrosoftDocs/minecraft-creator).
   - Os nomes de arquivos e identificadores que os biomas vanilla usam (Mojang/bedrock-samples).
     - Desde a versão 1.21.90 os biomas vanilla têm configurações próprias, que **têm prioridade** sobre um
       `lighting/global.json` de pack. Por isso o pack substitui **cada** arquivo vanilla no mesmo caminho e
       com o mesmo identificador.
     - Apenas nomes foram usados. Nenhum valor ou arquivo da Mojang foi copiado.
   - **Convenção dos normal maps:** o Bedrock espera normal maps no padrão DirectX (verde = Y para baixo).
     A documentação não diz isso. A conclusão veio da comparação entre os heightmaps e os normal maps
     feitos à mão do pack comunitário Vanilla RTX, que foram testados no jogo.
     - A correlação do canal verde com o gradiente da altura foi de −0,91 a −0,96, enquanto o vermelho deu
       +0,81 a +0,99.
     - O LabPBR usa a mesma convenção, então X e Y foram mantidos. O canal Z precisou ser reconstruído,
       porque no LabPBR o azul guarda AO.

## Arquivos entregues (pasta `dist/`)

| Arquivo | Conteúdo |
|---|---|
| `AuroraRealism_Bedrock_Shader.mcpack` | **"Shader" Vibrant Visuals:** 47 configurações vanilla substituídas, mais névoa, luzes locais, sombras e PBR padrão |
| `AuroraRealism_Bedrock_PBR.mcpack` | **Texturas PBR:** 84 texture sets (cor + MERS + normal) convertidos das 78 texturas originais do pack Java |
| `AuroraRealism_Bedrock.mcaddon` | Os dois packs juntos, para instalar com um clique |

## Como o shader Java foi transferido

| Recurso do Aurora (Java) | No Bedrock (Vibrant Visuals) | Como foi convertido |
|---|---|---|
| Atmosfera física (Rayleigh, Mie, ozônio), cor e intensidade do sol e da lua | `lighting/*.json` (keyframes), `atmospherics/*.json` | O **próprio código GLSL** `lib/atmosphere.glsl` é executado (Mesa) para 193 horários do dia. Saem a cor e a intensidade do sol e da lua e as cores do zênite e do horizonte (65 keyframes por trilha). |
| `sunPathRotation` | `orbital_offset_degrees` = 20° | Igual em todos os arquivos, porque o Bedrock não mistura esse valor entre biomas. |
| Névoa da manhã (`VL_MORNING_FOG`) | `sun_mie_strength` por hora | Mesma fórmula do composite1: 1 + 3·exp(−h²·40). |
| God rays: densidade, Mie g = 0,76, densidade por altura | `fogs/default_fog_setting.json` → `volumetric`, ativado por `biomes_client.json` | g do ar = 0,55, que é o g efetivo do Aurora (72% Mie com g 0,76 + 28% Rayleigh). A 1.0.0 usava 0,76, e os feixes só apareciam olhando quase direto para o sol. Debaixo d'água g = 0,66. |
| Absorção da água (Beer-Lambert 0,36/0,07/0,045 por bloco) e turbidez | `media_coefficients.water` | Mesmos valores. Atenção: o Vibrant Visuals usa só a luminância da absorção. |
| Ondas de Gerstner (±60° em torno do vento, crista mais aguda) | `water/water.json` → `waves` | `direction_increment` ≈ 74° e `shape` 1,6 vêm do Aurora. A 1.0.0 copiava os comprimentos de onda do Java ao pé da letra: ondas de 3 blocos quase paradas embaixo de detalhes 44× menores, que pareciam um normal map estático. A 1.0.1 usa ondas menores, suaves e mais rápidas: `frequency` 0,9, escala 1,18, `speed` 2,2 crescendo 4% por oitava, `sampleWidth` 0,9. |
| Cáusticas, cor da água | `caustics`, `particle_concentrations` (clorofila 1,2, sedimento 1,5, CDOM 0,8), `biome_water_color_contribution` = 0,105 | A 1.0.0 deixava a água azul demais: pouca partícula e 35% do azul forte do bioma vanilla. |
| Tonemap e grading (`SATURATION`, `CONTRAST`, `WHITE_BALANCE`, `EXPOSURE`) | `color_grading/*.json` | O AgX não existe no Bedrock. A versão 1.0.0 usava ACES e ficou clara e branca demais no jogo; a 1.0.1 usa **generic**, a curva ajustada pela Mojang que mantém mais saturação, com ganho 0,82, contraste ×1,10 e saturação ×1,12. O balanço de branco é aplicado como `white_balance`. |
| Luz de blocos em corpo negro de 3000 K (`BLOCK_LIGHT_TEMP`) | `local_lighting/local_lighting.json` | Mesma curva (Tanner Helland) → `#FFB16E` para tocha, lanterna, vela, glowstone, abóbora acesa, lâmpada e fogueira. |
| `MIN_LIGHT`, `SKY_LIGHT` | `ambient`, `sky.intensity` | |
| Sombras suaves (PCF/PCSS) | `shadows/global.json` → `soft_shadows` | |
| Material sem mapa PBR = dielétrico rugoso | `pbr/global.json` | MERS (0, 0, 255, 0) |
| LabPBR: suavidade, F0/metais, porosidade/SSS, emissão, normal | Texture sets `*_mers.png` + `*_normal.png` | Rugosidade = 1 − suavidade. Metal = G ≥ 230. SSS = (B − 65)/190. Emissão = A (255 → 0). Z do normal reconstruído. 50% do AO do material é aplicado na cor. |

**Variações por clima:** os 47 arquivos vanilla são de climas diferentes (frio, quente, deserto, mesa,
pântano, floresta escura, pale garden, cogumelo, cavernas exuberantes, Nether, End). Cada um recebe a mesma
física do Aurora com pequenas variações próprias deste pack, por exemplo:
- frio: mais azul e menos névoa;
- deserto e mesa: mais quente e com poeira;
- pântano: mais úmido e menos saturado;
- pale garden: quase sem cor.

## Histórico de versões

- **1.0.1:** correções depois do primeiro teste no jogo.
  - **Água:** estava azul demais, quase parada e parecia um normal map. Agora tem mais partículas, menos azul
    do bioma e ondas menores, suaves e em movimento.
  - **Imagem:** estava clara e branca demais, sem saturação. Agora usa o tonemap generic com ganho 0,82,
    Rayleigh mais forte de dia, nada de névoa Mie ao meio-dia, cores do céu mais escuras e luz do céu
    em 0,85.
  - **Feixes de luz:** não apareciam. Planícies, florestas, oceanos, rios e mais 30 biomas sem névoa
    volumétrica própria agora usam a névoa do pack, via `biomes_client.json`. A densidade subiu de 0,04
    para 0,06 e o g foi para 0,55.
- **1.0.0:** primeira versão.

## O que NÃO pode ser transferido (limites do Bedrock)

- O código dos shaders: raymarching próprio dos god rays, SSR próprio, TAA, bloom, PCSS e SSAO. O Vibrant
  Visuals tem versões próprias desses efeitos, mas elas não são programáveis.
- As 95 opções do menu do Iris e os perfis LOW/MEDIUM/HIGH/ULTRA. A qualidade é ajustada nas configurações
  de vídeo do próprio Bedrock.
- DOF, motion blur, aberração cromática, vinheta e granulação: o Vibrant Visuals não tem esses efeitos.
- O F0 de dielétricos (0–229 no LabPBR): o Bedrock só tem metal ou não-metal.
- O AO do material e o POM: o Bedrock não tem esses canais. Parte do AO foi aplicada na cor.
- A lateral do bloco de grama: o Bedrock monta essa lateral com uma máscara de tinta diferente. Para não
  quebrar o visual, essas duas texturas não foram convertidas.
- A névoa volumétrica do **ar**: 55 biomas vanilla definem a sua própria, e ela continua valendo neles (33 com densidade 0,05, 19 com zero, pale garden e sulfur caves com 0,07, e o End).
  - Exemplos: taiga, selva, pântano e floresta escura têm névoa; deserto, mesa e picos gelados têm densidade zero de propósito.
  - Os outros 34, entre eles planícies, florestas, oceanos e rios, usam a névoa do pack desde a 1.0.1.
  - Substituir os arquivos de névoa desses biomas apagaria também as cores de névoa de distância de cada um,
    e isso exigiria copiar valores da Mojang.
  - O pack também define a névoa da chuva e toda a névoa e os god rays **debaixo d'água**.
- As configurações de Nether e End (`nether_lighting`, `end_lighting` e as atmosferas do Nether) são
  **experimentais**. A documentação não diz como o Vibrant Visuals usa o "sol" nessas dimensões.

## Instalação (Windows 11, celular ou console com Vibrant Visuals)

1. Abra `AuroraRealism_Bedrock.mcaddon` com dois cliques. O Minecraft importa os dois packs.
   - Também é possível importar os dois `.mcpack` separadamente.
2. Ative o Vibrant Visuals: *Configurações → Vídeo → Modo gráfico → Vibrant Visuals*.
3. Ative os packs:
   - **Em um mundo:** *Editar mundo → Pacotes de recursos → Ativar* nos dois packs. Deixe
     **Aurora Realism – Vibrant Visuals acima** de Aurora Realism – PBR Textures.
   - **Global:** *Configurações → Armazenamento/Recursos globais*.
4. Requer **Minecraft Bedrock 26.0 (engine 1.26.0) ou mais novo**. Algumas configurações usam recursos do
   esquema 1.26.0.

## Como reconstruir

```bash
xvfb-run -a python3 tools/bedrock/build_bedrock.py
```

Esse comando:
- converte as texturas;
- executa o GLSL da atmosfera;
- gera os JSON;
- valida tudo;
- cria os pacotes em `dist/`.

`python3 tools/bedrock/preview_keyframes.py` desenha as trilhas de keyframes em
`documentation/bedrock_keyframes.png`.

![keyframes](bedrock_keyframes.png)

## Testes

**Feito aqui** (`tools/bedrock/validate_bedrock.py`, resultado em `tests/results/bedrock_validation.json`):
0 erros. A validação conferiu:
- Manifestos: `format_version` 2, UUIDs válidos e únicos, `min_engine_version` ≥ 1.21.120, capability `pbr`
  e ícone quadrado.
- Todos os JSON com JSON estrito, chaves permitidas e limites da documentação:
  - cor: contraste 0–4, ganho 0–10, temperatura 1000–15000 K, operador válido;
  - água: oitavas 1–30, profundidade 0–3 etc.;
  - névoa: g entre −1 e 1, coeficientes entre 0 e 1;
  - todos os keyframes com tempo entre 0 e 1.
- As regras de "mistura" da documentação: o mesmo `orbital_offset_degrees` e o mesmo operador de tone mapping
  em todos os arquivos.
- A cobertura: os 47 arquivos vanilla foram substituídos com o identificador correto, e os 40 identificadores
  que os biomas vanilla usam estão todos definidos.
- Os 84 texture sets, pelas regras de invalidez da documentação:
  - a camada de cor existe;
  - normal e heightmap não aparecem juntos, nem MER e MERS;
  - as imagens estão na mesma pasta e com o número certo de canais (MERS com 4);
  - todas as camadas têm o mesmo tamanho;
  - nenhum texel é metal e SSS ao mesmo tempo;
  - os normais são unitários;
  - o nome existe como textura vanilla do Bedrock.
- Teste negativo: 6 erros injetados de propósito foram todos detectados.

**Pendente (precisa do jogo):**
- O pack carrega sem `CONTENT_ERROR` no log de conteúdo.
- O visual do céu, sol e lua em cada hora do dia, e nos biomas frios, quentes, úmidos, Nether e End.
- Os normal maps no relevo certo.
- Água, cáusticas e névoa submersa.
- Folhas no modo opaco.
- O desempenho.
