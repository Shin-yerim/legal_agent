$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[Windows.Forms.Application]::EnableVisualStyles()
$base=$PSScriptRoot
$form=New-Object Windows.Forms.Form
$form.Text='Legal Desk | AI 법률 상담'
$form.Icon=New-Object Drawing.Icon((Join-Path $base 'legal-desk.ico'))
$form.ClientSize=New-Object Drawing.Size(1080,760)
$form.MinimumSize=New-Object Drawing.Size(920,700)
$form.StartPosition='CenterScreen'; $form.AutoScaleMode='Dpi'
$form.Font=New-Object Drawing.Font('맑은 고딕',10)
function Color($hex){return [Drawing.ColorTranslator]::FromHtml($hex)}
$form.BackColor=Color '#F3F5F9'; $form.ForeColor=Color '#233149'
function C($parent,$type,$text,$x,$y,$w,$h){
 $c=New-Object ("Windows.Forms."+$type)
 $c.Text=$text; $c.SetBounds($x,$y,$w,$h); $parent.Controls.Add($c); return $c
}
function B($parent,$text,$x,$y,$w,$bg,$fg){
 $b=C $parent Button $text $x $y $w 44
 $b.FlatStyle='Flat'; $b.FlatAppearance.BorderSize=0
 $b.BackColor=Color $bg; $b.ForeColor=Color $fg
 $b.Cursor=[Windows.Forms.Cursors]::Hand
 $b.Font=New-Object Drawing.Font('맑은 고딕',10,[Drawing.FontStyle]::Bold)
 return $b
}
$side=C $form Panel '' 0 0 224 760; $side.BackColor=Color '#17243B'
$brand=C $side Label 'LEGAL DESK' 24 30 190 34
$brand.Font=New-Object Drawing.Font('Segoe UI',17,[Drawing.FontStyle]::Bold); $brand.ForeColor=Color '#FFFFFF'
$tag=C $side Label 'AI 법률 상담' 26 72 174 26; $tag.ForeColor=Color '#BAC7DD'
$run=B $side '새 상담 시작' 24 145 176 '#DCE8FF' '#183962'
$save=B $side '결과 저장' 24 203 176 '#273750' '#FFFFFF'
$stop=B $side '실행 중지' 24 261 176 '#273750' '#F2C4C4'
$guide=C $side Label ("이용 순서"+[Environment]::NewLine+[Environment]::NewLine+"1. 새 상담 시작"+[Environment]::NewLine+"2. 상황 입력 후 보내기"+[Environment]::NewLine+"3. 추가 질문에 답변"+[Environment]::NewLine+"4. 결과 확인 및 저장") 26 350 180 180
$guide.ForeColor=Color '#C2CDE0'; $guide.Font=New-Object Drawing.Font('맑은 고딕',9)
$setup=B $side '실행 환경 준비' 24 642 176 '#273750' '#D5DFF0'
$sideNote=C $side Label '처음 사용하는 경우 한 번만' 26 698 180 24
$sideNote.ForeColor=Color '#9EADC5'; $sideNote.Font=New-Object Drawing.Font('맑은 고딕',8)
$title=C $form Label '상황을 들려주세요.' 254 27 700 44
$title.Font=New-Object Drawing.Font('맑은 고딕',21,[Drawing.FontStyle]::Bold)
$subtitle=C $form Label '사실관계를 정리하고, 관련 법령과 판례를 확인합니다.' 256 77 730 27
$subtitle.ForeColor=Color '#66758C'
$status=C $form Label '상담 시작을 눌러 주세요' 254 115 796 30
$status.BackColor=Color '#E5ECF7'; $status.ForeColor=Color '#36547C'
$status.TextAlign='MiddleLeft'; $status.Padding=New-Object Windows.Forms.Padding(10,0,0,0)
$card=C $form Panel '' 254 162 796 352; $card.BackColor=Color '#FFFFFF'
$resultTitle=C $card Label '상담 기록' 20 16 350 28
$resultTitle.Font=New-Object Drawing.Font('맑은 고딕',11,[Drawing.FontStyle]::Bold)
$out=C $card RichTextBox '' 20 53 756 279
$out.ReadOnly=$true; $out.BorderStyle='None'; $out.BackColor=Color '#FFFFFF'
$out.ForeColor=Color '#29374A'; $out.Font=New-Object Drawing.Font('맑은 고딕',10)
$out.ScrollBars='Vertical'; $out.DetectUrls=$false
$out.Text="반갑습니다."+[Environment]::NewLine+[Environment]::NewLine+"왼쪽의 새 상담 시작을 누른 뒤 아래에 상황을 적어 주세요."+[Environment]::NewLine+"언제, 어떤 일이 있었는지와 원하는 도움을 함께 적으면 좋습니다."+[Environment]::NewLine+[Environment]::NewLine+"진행 과정과 추가 질문, 최종 답변이 이곳에 표시됩니다."
$inputCard=C $form Panel '' 254 530 796 182; $inputCard.BackColor=Color '#FFFFFF'
$inputTitle=C $inputCard Label '상담 내용' 20 14 300 26
$inputTitle.Font=New-Object Drawing.Font('맑은 고딕',11,[Drawing.FontStyle]::Bold)
$hint=C $inputCard Label '추가 질문에 대한 답변도 여기에 입력하세요.' 20 43 620 23
$hint.ForeColor=Color '#718096'; $hint.Font=New-Object Drawing.Font('맑은 고딕',9)
$entry=C $inputCard TextBox '' 20 76 610 84
$entry.Multiline=$true; $entry.ScrollBars='Vertical'; $entry.BorderStyle='FixedSingle'
$entry.BackColor=Color '#F8FAFD'; $entry.Font=New-Object Drawing.Font('맑은 고딕',11)
$send=B $inputCard '보내기' 646 76 130 '#315FE7' '#FFFFFF'
$shortcut=C $inputCard Label 'Ctrl + Enter' 646 134 130 22
$shortcut.ForeColor=Color '#8290A5'; $shortcut.TextAlign='MiddleCenter'
$shortcut.Font=New-Object Drawing.Font('Segoe UI',9)
$footer=C $form Label '.env 자동 연결  |  상담 기록은 결과 저장 버튼으로 보관하세요.' 256 727 790 24
$footer.ForeColor=Color '#78869A'; $footer.Font=New-Object Drawing.Font('맑은 고딕',8)
$tabs=C $card TabControl '' 16 50 760 280
$conversationPage=New-Object Windows.Forms.TabPage
$conversationPage.Text='상담'
$logPage=New-Object Windows.Forms.TabPage
$logPage.Text='상세 로그'
$tabs.TabPages.Add($conversationPage); $tabs.TabPages.Add($logPage)
$card.Controls.Remove($out); $logPage.Controls.Add($out); $out.Dock='Fill'
$chat=C $conversationPage RichTextBox '' 0 0 730 250
$chat.Dock='Fill'; $chat.ReadOnly=$true; $chat.BorderStyle='None'
$chat.BackColor=Color '#FFFFFF'; $chat.ForeColor=Color '#29374A'
$normalFont=New-Object Drawing.Font('맑은 고딕',11)
$boldFont=New-Object Drawing.Font('맑은 고딕',11,[Drawing.FontStyle]::Bold)
$headingFont=New-Object Drawing.Font('맑은 고딕',14,[Drawing.FontStyle]::Bold)
$chat.Font=$normalFont; $chat.DetectUrls=$false
$chat.Text=$out.Text; $out.Clear()
$script:finalAnswer=$false; $script:followup=$false; $script:setupMode=$false; $script:stopped=$false
function ChatLine([string]$line){
 $chat.SelectionStart=$chat.TextLength; $chat.SelectionLength=0
 $chat.SelectionColor=Color '#29374A'; $chat.SelectionFont=$normalFont
 if($line -match '^#{1,6}\s+(.+)$'){
  $line=$Matches[1]
  $chat.AppendText([Environment]::NewLine)
  $chat.SelectionFont=$headingFont; $chat.SelectionColor=Color '#254FA8'
  $chat.AppendText(($line -replace '\*\*','')+[Environment]::NewLine)
 }else{
  $line=$line -replace '^\s*[-*]\s+','• '
  foreach($part in [regex]::Split($line,'(\*\*.*?\*\*)')){
   if($part.StartsWith('**') -and $part.EndsWith('**') -and $part.Length -ge 4){
    $chat.SelectionFont=$boldFont; $chat.AppendText($part.Substring(2,$part.Length-4))
   }else{$chat.SelectionFont=$normalFont; $chat.AppendText($part)}
  }
  $chat.AppendText([Environment]::NewLine)
 }
}
function ReadDisplayLine([string]$line){
 if($script:setupMode){return}
 $clean=$line.Trim()
 if($clean -eq '최종 답변'){
  $script:finalAnswer=$true; $script:followup=$false
  ChatLine '## 상담 결과'; $status.Text='답변 표시 중'; return
 }
 if($script:finalAnswer){
  if($clean -notmatch '^={3,}$'){ChatLine $line}
  return
 }
 if($clean -match '^AI:\s*(.*)$'){
  $message=$Matches[1]
  $script:followup=$true
  ChatLine ''; ChatLine '**상담 도우미**'; ChatLine $message
  $status.Text='추가 답변을 입력해 주세요'; return
 }
 if($script:followup -and $clean -match '^\d+\.\s'){ChatLine $line; return}
 if($clean.StartsWith('[')){
  $script:followup=$false
  if($clean -match '오류|실패'){$status.Text='일부 처리 실패 · 상세 로그 확인'}
  elseif($clean -match '최종 답변 생성'){$status.Text='최종 답변 작성 중'}
  elseif($clean -match '판례'){$status.Text='관련 판례 확인 중'}
  elseif($clean -match '조문|법령|참조'){$status.Text='관련 법령과 조문 확인 중'}
  elseif($clean -match '분석|사건'){$status.Text='질문과 사실관계 정리 중'}
 }
}
function LayoutDesk{
 $w=$form.ClientSize.Width; $h=$form.ClientSize.Height
 $side.Height=$h; $setup.Top=$h-118; $sideNote.Top=$h-62
 $cw=$w-284
 $title.Width=$cw; $subtitle.Width=$cw; $status.Width=$cw
 $card.SetBounds(254,162,$cw,$h-408)
 $tabs.SetBounds(16,50,$cw-32,$card.Height-66)
 $inputCard.SetBounds(254,$h-230,$cw,182)
 $entry.Width=$cw-186; $hint.Width=$cw-40
 $send.Left=$cw-150; $shortcut.Left=$send.Left
 $footer.Top=$h-33; $footer.Width=$cw
}
$form.Add_Resize({LayoutDesk})
LayoutDesk
$entry.Add_KeyDown({
 param($sender,$eventArgs)
 if($eventArgs.Control -and $eventArgs.KeyCode -eq [Windows.Forms.Keys]::Enter){
  $eventArgs.SuppressKeyPress=$true
  if($send.Enabled){$send.PerformClick()}
 }
})
$script:proc=$null; $script:streams=@(); $send.Enabled=$false
function StartWorker($exe,$arguments,$isSetup){
 $script:setupMode=$isSetup; $script:stopped=$false; $script:finalAnswer=$false; $script:followup=$false
 if($isSetup){$tabs.SelectedTab=$logPage}else{$tabs.SelectedTab=$conversationPage}
 $p=New-Object Diagnostics.Process
 $p.StartInfo.FileName=$exe; $p.StartInfo.Arguments=$arguments
 $p.StartInfo.WorkingDirectory=$base
 $p.StartInfo.UseShellExecute=$false; $p.StartInfo.CreateNoWindow=$true
 $p.StartInfo.RedirectStandardOutput=$true; $p.StartInfo.RedirectStandardError=$true
 $p.StartInfo.RedirectStandardInput=$true
 $p.StartInfo.StandardOutputEncoding=[Text.Encoding]::UTF8
 $p.StartInfo.StandardErrorEncoding=[Text.Encoding]::UTF8
 $p.StartInfo.EnvironmentVariables['PYTHONIOENCODING']='utf-8'
 $p.StartInfo.EnvironmentVariables['PYTHONUTF8']='1'
 [void]$p.Start(); $script:proc=$p; $script:streams=@()
 # Explicit UTF-8 writer: Windows PowerShell's default stdin encoding can corrupt Korean.
 $script:inputWriter=[IO.StreamWriter]::new($p.StandardInput.BaseStream,[Text.UTF8Encoding]::new($false))
 $script:inputWriter.AutoFlush=$true
 $send.Enabled=!$isSetup
 $entry.Enabled=!$isSetup
 if(!$isSetup){$entry.Focus()}
 foreach($reader in @($p.StandardOutput,$p.StandardError)){
  $buf=New-Object char[] 4096
  $script:streams+=@{Reader=$reader; Buffer=$buf; Task=$reader.ReadAsync($buf,0,4096); Done=$false; Pending=""; IsError=($reader -eq $p.StandardError)}
 }
 $run.Enabled=$false; $setup.Enabled=$false
 $status.Text=if($isSetup){'실행 환경 준비 중 · 상세 로그 참조'}else{'상담 내용을 입력해 주세요'}
}
$setup.Add_Click({
 try {StartWorker 'powershell.exe' ('-NoProfile -ExecutionPolicy Bypass -File "'+$base+'\setup.ps1"') $true}
 catch {[void][Windows.Forms.MessageBox]::Show($_.Exception.Message)}
})
$run.Add_Click({
 if(!(Test-Path "$base\runtime\ready.txt")){
  [void][Windows.Forms.MessageBox]::Show('왼쪽 아래 실행 환경 준비를 먼저 눌러 주세요.'); return
 }
 try {
  $out.Clear(); $chat.Clear(); ChatLine "상황을 입력하고 보내기를 눌러 주세요."
  StartWorker "$base\runtime\python.exe" ('-u "'+$base+'\1_team_project_law10.py"') $false
 } catch {[void][Windows.Forms.MessageBox]::Show($_.Exception.Message)}
})
$send.Add_Click({
 if($script:proc -and !$script:proc.HasExited -and $entry.Text.Trim()){
  try{
   $message=$entry.Text.Trim() -replace '\r?\n',' '
   $script:inputWriter.WriteLine($message)
   ChatLine ""; ChatLine "**나**"; ChatLine $message; $script:followup=$false; $status.Text="입력 내용을 분석 중"; $out.AppendText([Environment]::NewLine+'[나] '+$message+[Environment]::NewLine); $entry.Clear()
  } catch {[void][Windows.Forms.MessageBox]::Show($_.Exception.Message)}
 }
})
$stop.Add_Click({if($script:proc -and !$script:proc.HasExited){$script:stopped=$true; $script:proc.Kill()}})
$save.Add_Click({
 $d=New-Object Windows.Forms.SaveFileDialog
 $d.Filter='텍스트 파일 (*.txt)|*.txt'; $d.FileName='상담결과.txt'
 if($d.ShowDialog() -eq 'OK'){[IO.File]::WriteAllText($d.FileName,$chat.Text,[Text.Encoding]::UTF8)}
})
$timer=New-Object Windows.Forms.Timer; $timer.Interval=200
$timer.Add_Tick({
 foreach($s in $script:streams){
  if(!$s.Done -and $s.Task.IsCompleted){
   try {
    $n=$s.Task.GetAwaiter().GetResult()
    if($n -gt 0){
     $chunk=(-join $s.Buffer[0..($n-1)])
     $out.AppendText($chunk)
     if(!$s.IsError){
      $s.Pending+=$chunk
      while(($lineEnd=$s.Pending.IndexOf([char]10)) -ge 0){
       $displayLine=$s.Pending.Substring(0,$lineEnd).TrimEnd([char]13)
       $s.Pending=$s.Pending.Substring($lineEnd+1)
       ReadDisplayLine $displayLine
      }
     }
     $s.Task=$s.Reader.ReadAsync($s.Buffer,0,4096)
    }else{if($s.Pending -and !$s.IsError){ReadDisplayLine $s.Pending; $s.Pending=""}; $s.Done=$true}
   }catch{$s.Done=$true}
  }
 }
 if($script:proc -and $script:proc.HasExited -and !($script:streams | Where-Object {!$_.Done})){
  if($script:stopped){
   $status.Text='중지됨 · 새 상담 가능'
   if(!$script:setupMode){ChatLine ''; ChatLine '상담을 중지했습니다.'}
  }elseif($script:proc.ExitCode -ne 0){
   $status.Text='처리 실패 · 상세 로그 확인'
   if(!$script:setupMode){ChatLine ''; ChatLine '처리 중 오류가 발생했습니다. 상세 로그에서 오류 내용을 확인해 주세요.'}
  }elseif($script:setupMode){$status.Text='준비 완료 · 새 상담을 시작하세요'}
  else{
   $status.Text='상담 완료 · 결과를 저장할 수 있습니다'
   if(!$script:finalAnswer){ChatLine ''; ChatLine '처리가 종료되었습니다. 자세한 내용은 상세 로그에서 확인해 주세요.'}
  }
  $script:inputWriter.Dispose(); $script:proc.Dispose(); $script:proc=$null; $send.Enabled=$false; $entry.Enabled=$true
  $run.Enabled=$true; $setup.Enabled=$true
 }
})
$form.Add_FormClosing({$timer.Stop(); if($script:proc -and !$script:proc.HasExited){$script:stopped=$true; $script:proc.Kill()}})
$timer.Start()
[void]$form.ShowDialog()
