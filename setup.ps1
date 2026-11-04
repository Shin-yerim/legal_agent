$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
try {
 $r=Join-Path $PSScriptRoot 'runtime'
 New-Item -ItemType Directory -Path $r -Force | Out-Null
 [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12
 if(!(Test-Path "$r\python.exe")){
  Write-Output 'Python 다운로드 중...'
  Invoke-WebRequest 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip' -OutFile "$r\python.zip" -UseBasicParsing
  Expand-Archive -LiteralPath "$r\python.zip" -DestinationPath $r -Force
 }
 Set-Content "$r\python312._pth" -Encoding ASCII -Value @('python312.zip','.','..','Lib\site-packages','import site')
 if(!(Test-Path "$r\Lib\site-packages\pip")){
  Invoke-WebRequest 'https://bootstrap.pypa.io/get-pip.py' -OutFile "$r\get-pip.py" -UseBasicParsing
  & "$r\python.exe" "$r\get-pip.py" --no-warn-script-location
  if($LASTEXITCODE -ne 0){throw 'pip 준비 실패'}
 }
 & "$r\python.exe" -m pip install --disable-pip-version-check --no-warn-script-location requests python-dotenv 'pydantic>=2,<3' 'langchain-core>=0.3,<2' 'langchain-openai>=0.3,<2'
 if($LASTEXITCODE -ne 0){throw '패키지 설치 실패'}
 Set-Content "$r\ready.txt" 'ready'
 Write-Output '준비 완료. .env 파일을 준비하고 상담 시작을 누르세요.'
} catch {Write-Output $_.Exception.Message; exit 1}
