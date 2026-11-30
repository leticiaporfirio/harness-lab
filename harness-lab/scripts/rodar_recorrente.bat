@echo off
rem Checagem recorrente do estudo de agencias (agendador do Windows).
rem Roda o modo recorrente; so faz commit local quando houve execucao nova.
rem Nunca faz git push: publicar no GitHub e decisao humana.
rem Requer o uv no PATH do usuario que executa a tarefa agendada.
setlocal
cd /d "%~dp0.."
if not exist runs mkdir runs
set PYTHONIOENCODING=utf-8
echo ==== %date% %time% ==== >> runs\agendador.log

uv run python -m workflows.runner --modo recorrente --uf PE >> runs\agendador.log 2>&1
set RC=%errorlevel%

if "%RC%"=="10" (
  echo Sem dado novo: nenhum commit. >> runs\agendador.log
  exit /b 0
)
if not "%RC%"=="0" (
  echo ERRO: runner saiu com codigo %RC%. Nenhum commit. >> runs\agendador.log
  exit /b %RC%
)

for /f "usebackq tokens=1-3 delims=|" %%a in (`uv run python -m workflows.runner --resumo-estado`) do (
  set RUN_ID=%%a
  set ULTIMO=%%b
  set NIVEL=%%c
)
if "%RUN_ID%"=="" (
  echo ERRO: runs\estado.json sem run_id. Nenhum commit. >> runs\agendador.log
  exit /b 1
)

git add painel.html runs/historico_efeitos.csv runs/estado.json >> runs\agendador.log 2>&1
git commit -m "Execucao recorrente %RUN_ID%: dados ate %ULTIMO%, nivel %NIVEL%" >> runs\agendador.log 2>&1
git tag run-%RUN_ID% >> runs\agendador.log 2>&1
echo Commit e tag run-%RUN_ID% criados. >> runs\agendador.log
exit /b 0
