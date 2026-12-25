# DBMILESX | Publicação gradual

Use este guia para esta versão. Os READMEs anteriores descrevem versões antigas. O ZIP contém o projeto completo. Nenhuma conta externa foi alterada.

## 1. Antes de publicar

1. Anote o commit e o deployment atual. Preserve o original e confirme a janela de restauração ou backup do Neon. Se a main avançou desde o ZIP de 21/12, compare as mudanças antes de mesclar.
2. No Neon, abra o projeto e crie uma branch de teste a partir da produção. Em Connect selecione a branch nova e copie a conexão com pooling para a aplicação. A cópia pode conter dados reais. Restrinja o acesso e use contas de teste. Não cole senhas em chats ou no Git.
3. Na Vercel, abra o projeto e Settings → Environment Variables. Defina DATABASE_URL apenas para Preview da branch otimizar-dbmilesx com a conexão de teste. Use SECRET_KEY própria, APP_ENV=production, SESSION_HTTPS_ONLY=true e LOCAL_ADMIN_ENABLED=false. Isole Blob, e-mails e integrações de produção. Use uma URL de Preview correspondente em APP_URL. Não copie o segredo do cron para testes. Mantenha DB_FAST_SYNC, DB_VIDEO_BLOB e DB_SCHEMA_MANAGED desligados inicialmente.
4. No GitHub, crie a branch otimizar-dbmilesx. Extraia o ZIP. No Codespaces copie seu conteúdo para a raiz da branch, inclusive arquivos ocultos, sem apagar .git nem variáveis locais. Remova da branch a antiga app/static/vendor depois de conferir o conteúdo em public/static/vendor. Evite manter duas cópias. Confira git status e git diff. Não inclua .env, banco ou uploads. Faça commit e push da branch. Confira se a Vercel gerou Preview, não Production.
5. Use Python 3.12. No terminal da raiz, rode em ambiente isolado
   python -m pip install -r requirements.txt pytest
   python -m pytest tests -q
   python scripts/benchmark_local_performance.py --rows 1250 --runs 5
   npm ci --ignore-scripts
   node --check api/tutorial-link.js

## 2. Conferência do Preview

- No navegador, confira /health, login, MFA opcional, acesso por empresa, fotos e troca do avatar. O preset permanece personalizado e a região gru1. Confira em Network se /static/vendor/leitor-voo/pdf.min.js responde 200 com JavaScript e sem invocar Python nos logs. Teste importar print e PDF. Só o leitor foi movido para public. Os demais arquivos continuam com cache existente. Nenhum upload privado deve ir para public.
- Abra /diagnostics/performance antes e depois, com a mesma conexão e dados. Compare cinco execuções. No quadro, teste pesquisa antiga, responsável, mudança de fase, paginação e totais. Cada página tem 30 cartões no conjunto das colunas. Valores e contagens são da página. Para pesquisar uma fase, filtre o status. Na agenda, confira ida, volta, conexão, etiquetas e datas, 50 voos por página.
- Em duas contas da mesma empresa, edite uma cotação. A outra deve avisar ou recarregar quando ociosa. O intervalo é de 30 s em uso, 90 s após 1 minuto parado, com pausa após 5 minutos ou aba oculta. Abas do mesmo usuário podem reutilizar a resposta por 10 s. Ao voltar, interaja ou dê foco. Valide formulários não salvos e o funcionamento do check-in. O recarregamento continua sendo da tela inteira.
- Confirme cálculo, bagagem, milhas, lucro, Pix, WhatsApp, PDF, salvar, reabrir e excluir uma cotação fictícia. Não faça envios a clientes reais. Confira isolamento entre empresas.

## 3. Neon opcional, primeiro na branch de teste

- No SQL Editor, confira branch e banco. Execute cada linha de migrations/indices.sql individualmente, fora de transação. Verifique nomes e índices equivalentes antes de criar. Índices aumentam uso de disco e custo de escrita. Compare os tempos antes de manter.
- Execute migrations/otimizar.sql inteiro. Requer schema public e tabelas do projeto existentes. Confira se a conta de execução da aplicação pode ler e atualizar dbm_versions. Faça uma alteração de teste e consulte SELECT * FROM public.dbm_versions LIMIT 10; a revisão da empresa deve aumentar. Teste também duas gravações simultâneas. Os gatilhos rodam na transação e podem atrasar ou bloquear uma gravação se mal configurados.
- Só então adicione DB_FAST_SYNC=1 em Preview e faça Redeploy. O modo rápido usa uma leitura de versão além da autenticação. O aviso é genérico e pode incluir alterações próprias. Sem a opção, vale o método anterior. Para desfazer, retire a variável, publique novamente e execute migrations/reverter_sync.sql na mesma branch. O script preserva tabela e índices. Se reinstalar os gatilhos, reteste.
- DB_SCHEMA_MANAGED=1 é opcional. Ative apenas se incorporar ao processo de cada publicação o comando python -m scripts.preparar_neon em ambiente seguro, antes do deploy, com DATABASE_URL direta da branch alvo. Ele pode criar tabelas e colunas. Revise avisos. Sem esse processo deixe desligado. Outras verificações sob demanda continuam.
- Compare a região do banco e gru1. Não migre só por essa diferença. Confira autosuspensão e consumo em CU-h. Não reduza capacidade sem testar o horário de pico.

## 4. Vídeos privados opcionais

Mantenha os arquivos locais até comprovar a reprodução. Use um store Vercel Blob privado conectado ao ambiente correspondente com BLOB_READ_WRITE_TOKEN. Para testar, envie app/media/tutorial-cotacao-dbmilesx.mp4 como tutoriais/cotacao.mp4 e os outros sete arquivos de app/media/tutoriais com seus nomes em tutoriais/. Ignore o segundo tutorial-cotacao-dbmilesx.mp4 da subpasta, que não consta no catálogo ativo. Não acrescente sufixos aleatórios. Nunca publique os vídeos em public.

Ative DB_VIDEO_BLOB=1 e faça Redeploy. Confira todos os oito vídeos, avanço, pausa, retorno, áudio e bloqueio sem login. O link temporário permite leitura por até cinco minutos a quem o receber. Não compartilhe links ou logs com tokens. Compare custos de operações e tráfego do Blob. Somente depois dos testes acrescente /app/media/ ao .vercelignore e publique de novo. Para voltar, restaure a pasta no deploy e remova a variável no mesmo deploy. Os vídeos originais estão no ZIP.

## 5. Produção e retorno

Aprove primeiro o Preview. Mescle somente o código validado. Não promova um ambiente ligado ao banco de teste. Preserve variáveis de produção. Ative uma opção por vez, repetindo o SQL necessário no banco correto antes da respectiva variável. Cada mudança de variável requer novo deploy. Monitore 401, 404, 500, tempo de resposta, CPU, memória, invocações, bytes, CU-h e operações Blob por sete dias comparáveis. Confira o cron diário de check-in e CRON_SECRET. Remova a branch de teste quando não for mais necessária.

Em caso de falha, restaure o deployment anterior na Vercel e confira as variáveis. Reverter o deploy não desfaz o SQL. Se gatilhos causarem falha de escrita, use o script de reversão. Não restaure um banco antigo sobre vendas novas sem avaliar os dados.

## Limites

A busca textual do quadro ainda lê JSON em lotes. A agenda ordena e filtra em memória antes de paginar. Para migrar essas operações integralmente ao SQL e oferecer totais globais exatos será preciso normalizar os trechos e valores antigos e conferir a reconciliação. Chat antigo permanece desativado, com módulos históricos preservados. Não foram alteradas fórmulas comerciais. O teste local não mede cobrança nem latência real do Neon.
