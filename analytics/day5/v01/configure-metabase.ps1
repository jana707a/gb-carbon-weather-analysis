
#Requires -Version 7.4
param([switch]$ValidateOnly,[switch]$OperationalV07Only)
$ErrorActionPreference='Stop'
$base='http://127.0.0.1:5305'
function Invoke-Day5Api($path,$body,$method='Get'){
 try{
  $argsForRequest=@{Uri="$base$path";TimeoutSec=20;Method=$method}
  if($headers){$argsForRequest.Headers=$headers}
  if($null -ne $body){$argsForRequest.ContentType='application/json';$argsForRequest.Body=ConvertTo-Json -InputObject $body -Compress -Depth 50}
  Invoke-RestMethod @argsForRequest
 }catch{
  $detail=''
  if($path -eq '/api/dataset'){
   $bodyText=[string]$_.ErrorDetails.Message
   $detail=([regex]::Matches($bodyText,'(?i)missing required key|disallowed key|invalid query|invalid type|template-tags|widget-type|parameters|category|string/=|target|syntax error|does not exist|value|dimension|database|overload|too many|cannot compare|operator does not exist').Value | Sort-Object -Unique) -join ','
  }
  throw "Metabase $method $path failed (HTTP $([int]$_.Exception.Response.StatusCode), $($_.Exception.GetType().Name), $detail)."
 }
}
$password=[IO.File]::ReadAllText((Join-Path $env:LOCALAPPDATA 'gbcw-day5-i02/metabase-admin-password')).TrimEnd([char]13,[char]10)
$session=Invoke-Day5Api '/api/session' @{username='admin@day5.example';password=$password} Post
if(!$session.id){throw 'Metabase authentication acknowledgement missing'}
$headers=@{'X-Metabase-Session'=$session.id}
$db=@((Invoke-Day5Api '/api/database').data | Where-Object {$_.name -ceq 'Day 5 Analytics' -and $_.engine -ceq 'postgres'})
if($db.Count -ne 1){throw 'Expected exactly one analytics registration'}
$dbId=$db[0].id
$metadata=Invoke-Day5Api "/api/database/$dbId/metadata"
$carbon=@($metadata.tables | Where-Object {$_.schema -ceq 'public' -and $_.name -ceq 'carbon_intensity'})
$field=@($carbon.fields | Where-Object {$_.name -ceq 'period_start'})
if($carbon.Count -ne 1 -or $field.Count -ne 1){throw 'Expected one Carbon timestamp metadata field'}
$fieldId=$field[0].id
function New-DateTag {
 @{id='0671bc36-0dd3-4868-88ff-4420f364a640';name='date_range';'display-name'='Date Range';type='dimension';dimension=@('field',$fieldId,$null);'widget-type'='date/all-options';alias='calendar.hour_utc'}
}
function New-NativeQuery($query,$tags){
 @{database=$dbId;'lib/type'='mbql/query';stages=@(@{'lib/type'='mbql.stage/native';native=$query;'template-tags'=$tags})}
}

$root=$PSScriptRoot
$boardName='GB Carbon Weather Day 5'
$parameters=@(
 @{id='d5date01';name='Date Range';slug='date_range';type='date/all-options';default='2026-12-03~2026-12-03';required=$true}
 @{id='d5city01';name='City';slug='city';type='string/=';isMultiSelect=$false;values_source_type='static-list';values_source_config=@{values=@('London','Manchester','Edinburgh')}}
 @{id='d5fuel01';name='Fuel Type';slug='fuel_type';type='string/=';isMultiSelect=$false;values_source_type='static-list';values_source_config=@{values=@('biomass','coal','imports','gas','nuclear','other','hydro','solar','wind')}}
)
function Read-OwnerQuery($pattern,[switch]$Serving,[switch]$UseOperationalBounds){
 $directory=if($Serving){"$root/serving"}else{"$root/sql"}
 $source=@(Get-ChildItem -LiteralPath $directory -Recurse -File -Filter $pattern)
 if($source.Count -ne 1){throw "Unexpected owner SQL source: $pattern"}
 $text=[IO.File]::ReadAllText($source[0].FullName)
 $header=[regex]::new('(?ms)(?<with>^WITH\s+)(?<cte>bound_params|params_raw|params)\s+AS\s*\(.*?^\),')
 $match=$header.Match($text)
 if(!$match.Success){throw "No leading parameter CTE: $pattern"}
 $cte=$match.Groups['cte'].Value
 if($UseOperationalBounds){
  $binding=$match.Groups['with'].Value+"$cte AS (SELECT start_utc, end_utc FROM operational_bounds),"
  return ($text.Remove($match.Index,$match.Length).Insert($match.Index,$binding) -replace '(?m)^\s*--[^\r\n]*','' -replace ';\s*$','')
 }
 $calendar=@'
calendar_hours AS (
    SELECT h.hour_utc FROM generate_series(
        TIMESTAMPTZ '2025-12-31T23:00:00Z', TIMESTAMPTZ '2027-01-01T00:00:00Z', INTERVAL '1 hour'
    ) AS h(hour_utc)
),
selected_calendar AS (
    SELECT min(calendar.hour_utc) AS first_hour, max(calendar.hour_utc) AS last_hour, count(*) AS selected_hours
    FROM calendar_hours AS calendar WHERE {{date_range}}
),
'@
 $bounds="SELECT first_hour AS start_utc, last_hour + INTERVAL '1 hour' AS end_utc"
 if($pattern -like '*forecast_asof*'){
  $bounds=@'
SELECT greatest(first_hour, TIMESTAMPTZ '2026-12-03T11:00:00Z') AS start_utc,
           least(last_hour + INTERVAL '1 hour', TIMESTAMPTZ '2026-12-03T13:00:00Z') AS end_utc,
           TIMESTAMPTZ '2026-12-03T11:00:00Z' AS evaluation_cutoff
'@
 }
 $adapter=$match.Groups['with'].Value+$calendar+[Environment]::NewLine+@"
$cte AS (
    $bounds
    FROM selected_calendar
    WHERE first_hour >= TIMESTAMPTZ '2026-01-01T00:00:00Z'
      AND last_hour < TIMESTAMPTZ '2027-01-01T00:00:00Z'
      AND selected_hours BETWEEN 1 AND 48
      AND selected_hours = 1 + extract(epoch FROM (last_hour - first_hour)) / 3600
),
"@
 $sql=$text.Remove($match.Index,$match.Length).Insert($match.Index,$adapter) -replace '(?m)^\s*--[^\r\n]*',''
 if($sql -match '\{\{(?:start|end)_utc\}\}|\$[123]\b'){throw "Unresolved temporal binding: $pattern"}
 $sql
}
function New-TextTag($name,$label,$id){
 @{id=$id;name=$name;'display-name'=$label;type='text';required=$false}
}
function New-ParameterMapping($cardId,$parameter,$kind){
 @{card_id=$cardId;parameter_id=$parameter.id;target=@($kind,@('template-tag',$parameter.slug))}
}
function Test-Question($query,$city,$fuel){
 $probe=$query.Clone()
 $probe.parameters=@(@{type='date/range';target=@('dimension',@('template-tag','date_range'));value='2026-12-03~2026-12-03'})
 if($city){$probe.parameters+=@{type='string/=';target=@('variable',@('template-tag','city'));value=@($city)}}
 if($fuel){$probe.parameters+=@{type='string/=';target=@('variable',@('template-tag','fuel_type'));value=@($fuel)}}
 try{$response=Invoke-Day5Api '/api/dataset' $probe Post}
 catch{throw "Pre-save binding with City=$([bool]$city), Fuel=$([bool]$fuel): $_"}
 if($response.status -ne 'completed'){throw 'Central Metabase native question binding failed'}
 $response.data.rows.Count
}
$cards=@(
 @{key='V01';title='GB carbon intensity';file='D5-J-V01_carbon.sql';display='line';x=@('hour_utc');y=@('forecast_gco2_kwh','actual_gco2_kwh');r=0;c=0;w=24;desc='NESO latest stored forecast and currently stored Actual estimate, gCO2/kWh. An incomplete hour is a gap.'}
 @{key='V01';title='Actual mean (3 full hours)';file='D5-J-V01_moving_average.sql';display='table';availability=$true;r=6;c=0;w=13;desc='Trailing three-hour mean of Carbon Actual (gCO₂/kWh). Each UTC hour requires two non-NULL Actual half-hours. The mean is unavailable when any of the three consecutive hours is incomplete.'}
 @{key='V01';title='Fixed-cutoff forecast evaluation';file='D5-J-V01_forecast_asof.sql';display='table';r=6;c=13;w=11;desc='Predeclared 3 December cohort [11:00,13:00) UTC. Cutoff 11:00 UTC; collection time is a lead-time proxy. Review paired n before interpreting.'}
 @{key='V01';title='Carbon and national wind-share context';file='D5-J-V01_carbon_generation.sql';display='table';r=12;c=0;w=24;desc='Fixed Wind, with independent Forecast and Actual eligibility.'}
 @{key='V02';title='National generation shares';file='D5-R-V02_generation.sql';display='line';x=@('hour_utc','fuel_code');y=@('share_pct');fuel=$true;r=18;c=0;w=24;desc='NESO duration-weighted percent. Nine-fuel completeness is evaluated before fuel selection.'}
 @{key='V03';title='Modeled wind at 80 m and 180 m';file='D5-T-V03_wind.sql';display='line';x=@('hour_utc','wind_series');y=@('Wind speed (km/h)');wrap='SELECT owner_output.hour_utc, owner_output.city || '' '' || replace(s.height, '' '', '''') AS wind_series, s.speed_kmh AS "Wind speed (km/h)"';predicate='CROSS JOIN LATERAL (VALUES (''80 m'', owner_output.wind80_kmh), (''180 m'', owner_output.wind180_kmh)) AS s(height, speed_kmh) ORDER BY owner_output.hour_utc, wind_series;';yTitle='Wind speed (km/h)';city=$true;r=24;c=0;w=12;desc='Open-Meteo grid forecast at H in km/h.'}
 @{key='V03';title='Modeled wind direction';file='D5-T-V03_wind.sql';display='table';wrap='SELECT hour_utc, city, direction80_deg, direction180_deg, direction80_status, direction180_status';city=$true;r=30;c=0;w=24;desc='Circular degrees, separately for both heights.'}
 @{key='V04';title='Modeled sunshine duration';file='D5-T-V04_sunshine.sql';display='line';x=@('hour_utc','city');y=@('Sunshine (seconds)');wrap='SELECT hour_utc, city, sunshine_seconds AS "Sunshine (seconds)"';predicate='ORDER BY hour_utc, city;';yTitle='Sunshine duration (seconds)';city=$true;r=24;c=12;w=12;desc='Seconds over [H,H+1) from the H+1 Open-Meteo row. Zero is valid.'}
 @{key='V05';title='Wind share and modeled wind at 80 m';file='D5-T-V05_wind_generation.sql';display='scatter';x=@('national_wind_share_pct','city');y=@('wind80_kmh');wrap='SELECT *';predicate='WHERE pair_eligible_80m';city=$true;r=36;c=0;w=12;desc='Eligible city pairs only. National shares are nonadditive across cities.'}
 @{key='V05';title='Wind share and modeled wind at 180 m';file='D5-T-V05_wind_generation.sql';display='scatter';x=@('national_wind_share_pct','city');y=@('wind180_kmh');wrap='SELECT *';predicate='WHERE pair_eligible_180m';city=$true;r=36;c=12;w=12;desc='Eligible city pairs only. National shares are nonadditive across cities.'}
 @{key='V06';title='Solar share and modeled sunshine';file='D5-T-V06_solar_sunshine.sql';display='scatter';x=@('national_solar_share_pct','city');y=@('sunshine_seconds');wrap='SELECT *';predicate='WHERE pair_eligible';city=$true;r=42;c=0;w=12;desc='Eligible national solar and city sunshine pairs. Zero is valid.'}
 @{key='V07';title='Requested-window coverage';file='D5-R-V07_coverage.sql';display='table';city=$true;fuel=$true;r=48;c=0;w=24;desc="Requested-window coverage for Carbon and Weather. Generation rows on this card have no operational denominator. See ‘Generation operational due coverage’ for confirmed due hours, ‘Collection outcomes by slot’ for outcomes and run finishes, and ‘Current dataset observation freshness’ for observation times."}
 @{key='V07';title='National generation deviation hours';file='D5-R-V02_generation.sql';display='table';wrap='SELECT count(DISTINCT hour_utc) FILTER (WHERE sum_warning IS NOT NULL) AS eligible_hours, CASE WHEN count(DISTINCT hour_utc) FILTER (WHERE sum_warning IS NOT NULL) > 0 THEN count(DISTINCT hour_utc) FILTER (WHERE sum_warning IS TRUE) END AS warning_hours';r=42;c=12;w=12;desc='Distinct evaluable national hours with deviation above 1 pp. NULL warning count means no evaluable hour. Independent of City and Fuel.'}
 @{key='V05';title='Wind pair coverage by city';file='D5-T-V05_wind_generation.sql';display='table';wrap='SELECT DISTINCT city, expected_pair_count_per_city, valid_pair_count_80m, pair_coverage_80m_pct, valid_pair_count_180m, pair_coverage_180m_pct';predicate='ORDER BY city';city=$true;r=54;c=0;w=12;desc='Counts and coverage for each height, including cities with no eligible pair.'}
 @{key='V06';title='Solar pair coverage by city';file='D5-T-V06_solar_sunshine.sql';display='table';wrap='SELECT DISTINCT city, expected_pair_count_per_city, valid_pair_count_per_city, pair_coverage_pct';predicate='ORDER BY city';city=$true;r=54;c=12;w=12;desc='City-level counts and coverage include cities with no eligible pair.'}
)
# The question descriptions carry attribution adjacent to their own source context.
# Their Markdown rendering is an explicit rehearsal check on the pinned release.
$weatherCredit='Weather data: [Open-Meteo](https://open-meteo.com/) ([CC BY 4.0](https://open-meteo.com/en/licence)). Project transformations include UTC alignment, selection, aggregation and pairing where applicable.'
foreach($card in $cards){
 if($card.key -cin @('V03','V04','V05','V06') -or ($card.key -ceq 'V07' -and $card.title -ceq 'Requested-window coverage')){
  $card.desc += ([string][char]10+[char]10+$weatherCredit)
 }
}
$baselineCount=$cards.Count
if($OperationalV07Only){
 $cards=@(
  @{key='V07';title='Collection outcomes by slot';file='V07_cycle_outcomes.sql';display='table';serving=$true;r=60;c=0;w=24;desc='Committed outcomes by UTC slot and dataset. Successful run finish and last changed run finish are separate. Change time is a run-finish proxy.'}
  @{key='V07';title='Current dataset observation freshness';file='V07_current_observation.sql';display='table';serving=$true;current=$true;r=66;c=0;w=24;desc='Current successful observation per dataset, independent of dashboard filters. Carbon Actual observation and exact change are field-level measures.'}
  @{key='V07';title='Generation operational due coverage';file='V07_generation_operational_coverage.sql';display='table';serving=$true;fuel=$true;operational=$true;r=72;c=0;w=24;desc='Distinct due UTC fuel-hours from confirmed slots. Unmapped slots remain pending. A confirmed empty scope displays N/A.'}
 )
}
foreach($card in $cards){
 $card.name="$($card.key) · $($card.title)"
 if($card.current){
  $sql=[IO.File]::ReadAllText((Join-Path "$root/serving" $card.file))
 }else{
  $sql=Read-OwnerQuery $card.file -Serving:$card.serving
 }
 if($card.operational){
  $ownerSql=(Read-OwnerQuery 'D5-R-V02_generation.sql' -UseOperationalBounds).Replace('[[AND fuel_code = {{fuel_type}}]]','')
  $inner='WITH operational_bounds AS (SELECT start_utc, end_utc FROM params) SELECT * FROM ('+$ownerSql+') AS owner_output'
  $sql=$sql.Replace('{{generation_hour_fuel}}',$inner)
 }
 if($card.title -like '*deviation*'){$sql=$sql.Replace('[[AND fuel_code = {{fuel_type}}]]','')}
 if($card.availability){
  $owner=($sql -replace '\r\n', [string][char]10).TrimEnd()
  if(!$owner.EndsWith(';') -or [regex]::Matches($owner,';').Count -ne 1){throw 'Unexpected availability SQL terminator'}
  $prefix=@'
SELECT
    CASE WHEN actual_moving_average_3h IS NULL
         THEN 'Unavailable: need 3 complete Actual hours'
         ELSE 'Available'
    END AS actual_mean_status,
    hour_utc,
    complete_hours_in_window,
    actual_moving_average_3h AS "Actual mean (gCO2/kWh)"
FROM (
'@
  $sql=$prefix+[char]10+$owner.Substring(0,$owner.Length-1)+[char]10+') AS owner_output'+[char]10+'ORDER BY hour_utc;'
  if([Convert]::ToHexString([Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes($sql))).ToLowerInvariant() -cne '34258eefb012bb27d66e5f3a72f9dff6d80f2d55e3cec1ed744d3b7df362bc7b'){throw 'Unexpected availability SQL digest'}
 }elseif($card.wrap){
  $body=($sql -replace '(?m)^\s*--[^\r\n]*','') -replace ';\s*$',''
  $sql="$($card.wrap) FROM ($body) AS owner_output $($card.predicate)"
 }
 $tags=@{}
 if(!$card.current){$tags.date_range=New-DateTag}
 if($card.city){$tags.city=New-TextTag 'city' 'City' 'e74ec28c-02a7-4bf3-8f93-b155b17f0ef5'}
 if($card.fuel){$tags.fuel_type=New-TextTag 'fuel_type' 'Fuel Type' 'e57bc63d-e6bb-4e3c-a9dc-5736d48a66be'}
 $card.query=New-NativeQuery $sql $tags
}
if($OperationalV07Only){
 foreach($card in $cards){
  $probe=$card.query.Clone()
  if(!$card.current){
   $probe.parameters=@(@{type='date/range';target=@('dimension',@('template-tag','date_range'));value='2026-12-03~2026-12-03'})
  }
  $response=Invoke-Day5Api '/api/dataset' $probe Post
  if($response.status -ne 'completed'){throw "V07 JDBC check failed: $($card.title)"}
  $rows=$response.data.rows
  if($card.current){
   if($rows.Count -ne 3 -or @($rows.Where({$null -ne $_[1]})).Count){throw 'Unexpected pre-live freshness state'}
  }elseif($card.operational){
   if($rows.Count -ne 9 -or @($rows.Where({$_[1] -ne 'PENDING_MAPPING' -or $_[2] -ne 0 -or $_[3] -ne 6 -or $null -ne $_[4]})).Count){
    throw 'Unexpected pre-live Generation operational state'
   }
  }elseif($rows.Count -ne 18 -or @($rows.Where({$_[2] -ne 'PENDING'})).Count){throw 'Unexpected pre-live outcome state'}
  "V07 JDBC pre-live check | $($rows.Count) rows | $($card.title)"
 }
}else{
 $checks=@(
  (Test-Question $cards[11].query 'London' 'wind'),
  (Test-Question $cards[4].query $null 'wind'),
  (Test-Question $cards[2].query $null $null),
  (Test-Question $cards[12].query $null $null)
 )
 if(($checks -join ',') -ne '8,24,4,1'){throw "Unexpected Metabase pre-save probes: $($checks -join ',')"}
 "Metabase pre-save readback: $($checks -join ',') (V07 filtered, V02 wind, J02, warnings)"
}
if($ValidateOnly){return}

$list=@(Invoke-Day5Api '/api/dashboard' | ForEach-Object {$_})
$existing=@($list | Where-Object {$_.name -ceq $boardName})
if($existing.Count -gt 1){throw 'Duplicate project dashboard names'}
if($existing.Count -eq 1){
 $board=Invoke-Day5Api "/api/dashboard/$($existing[0].id)"
}else{
 if($OperationalV07Only){throw 'The existing Day 5 dashboard is required'}
 $board=Invoke-Day5Api '/api/dashboard' @{
  name=$boardName
 } Post
}
if(!$board.id){throw 'No dashboard acknowledgement'}
if($OperationalV07Only -and (($board.parameters.id | Sort-Object) -join ',') -ne (($parameters.id | Sort-Object) -join ',')){
 throw 'The existing Day 5 dashboard filter identities differ'
}
"Dashboard ID: $($board.id)"
$entries=@(Invoke-Day5Api '/api/card' | ForEach-Object {$_})
$grid=[Collections.Generic.List[object]]::new()
foreach($card in $cards){
 $matches=@($entries | Where-Object {$_.name -ceq $card.name})
 if($matches.Count -gt 1 -or ($matches.Count -eq 1 -and $matches[0].dashboard_id -ne $board.id)){
  throw "Unexpected existing question: $($card.title)"
 }
 if($matches.Count -eq 1){
  $saved=Invoke-Day5Api "/api/card/$($matches[0].id)"
  if($saved.dataset_query.stages[0].native -cne $card.query.stages[0].native){throw "Existing question SQL differs: $($card.title)"}
 }else{
  $viz=@{}
  if($card.availability){
   $viz['column_settings']=@{
    '["name","actual_mean_status"]'=@{column_title='Status';text_wrapping=$true}
    '["name","hour_utc"]'=@{column_title='UTC hour';date_style='YYYY/M/D';time_style='HH:mm'}
    '["name","complete_hours_in_window"]'=@{column_title='Full hrs'}
    '["name","Actual mean (gCO2/kWh)"]'=@{column_title='Mean (gCO2/kWh)'}
   }
   $viz['table.column_widths']=@(122)
  }
  if($card.x){$viz['graph.dimensions']=$card.x}
  if($card.y){$viz['graph.metrics']=$card.y}
  if($card.yTitle){$viz['graph.y_axis.title']=$card.yTitle}
  if($card.display -eq 'line'){$viz['graph.missing']='none'}
  $saved=Invoke-Day5Api '/api/card' @{
   name=$card.name;description=$card.desc;type='question';display=$card.display
   database_id=$dbId;dashboard_id=$board.id;dataset_query=$card.query;visualization_settings=$viz
  } Post
 }
 if(!$saved.id){throw "No question acknowledgement: $($card.title)"}
 $mappings=@()
 if(!$card.current){$mappings+=New-ParameterMapping $saved.id $parameters[0] 'dimension'}
 if($card.city){$mappings+=New-ParameterMapping $saved.id $parameters[1] 'variable'}
 if($card.fuel){$mappings+=New-ParameterMapping $saved.id $parameters[2] 'variable'}
 $grid.Add(@{id=-$grid.Count-1;card_id=$saved.id;row=$card.r;col=$card.c;size_x=$card.w;size_y=6;parameter_mappings=$mappings})
 "$($card.key)|$($saved.id)|$($card.title)"
}
$board=Invoke-Day5Api "/api/dashboard/$($board.id)"
$existingCards=[Collections.Generic.List[object]]::new()
foreach($dc in @($board.dashcards)){
 $match=@($grid | Where-Object {$_.card_id -eq $dc.card_id})
 if($OperationalV07Only -and $match.Count -eq 0){
  $existingCards.Add($dc)
  continue
 }
 if($match.Count -ne 1){throw 'Unexpected dashboard card; refusing layout replacement'}
 $match[0].id=$dc.id
}
$description='Date Range is required. Use the calendar to select both bounds for one or two UTC calendar days. Check both displayed dates before selecting Apply. The picker may silently adjust an invalid typed date or restore a cleared bound. If either date is missing or wrong, select both dates again in the calendar. GB electricity and modeled weather from the NESO Carbon Intensity API (CC BY 4.0) and Open-Meteo forecasts (CC BY 4.0). Published Actual estimates, duration-weighted generation shares, and H+1 sunshine alignment.'
$creditPlacements=@()
if($OperationalV07Only){
 if($existingCards.Count -ne $baselineCount){throw 'Unexpected existing project card count; refusing layout replacement'}
 $placements=@($existingCards.ToArray()+$grid.ToArray())
 # Insert one native Text card before each Weather display group.
 $creditRows=@(24,36,48,54)
 $weatherDisplayCredit=$weatherCredit.Replace('https://open-meteo.com/en/licence','https://creativecommons.org/licenses/by/4.0/').Replace('Weather data:','Weather data by')
 for($i=0;$i -lt $creditRows.Count;$i++){
  $creditPlacements+=@{
   id=-($grid.Count+$i+1);card_id=$null;dashboard_tab_id=$existingCards[0].dashboard_tab_id
   row=($creditRows[$i]+2*$i);col=0;size_x=24;size_y=2;parameter_mappings=@();series=@()
   visualization_settings=@{
    virtual_card=@{name=$null;dataset_query=@{};display='text';visualization_settings=@{};archived=$false}
    text=$weatherDisplayCredit
   }
  }
 }
 foreach($placement in $placements){
  $row=[int]$placement.row
  if(@($creditRows | Where-Object {$_ -gt $row -and $_ -lt ($row+$placement.size_y)}).Count){
   throw 'Weather credit would overlap an existing placement'
  }
  $placement.row=$row+2*@($creditRows | Where-Object {$_ -le $row}).Count
 }
 $null=Invoke-Day5Api "/api/dashboard/$($board.id)" @{dashcards=($placements+$creditPlacements)} Put
}else{
 $null=Invoke-Day5Api "/api/dashboard/$($board.id)" @{description=$description;parameters=$parameters;dashcards=$grid.ToArray()} Put
}
$readback=Invoke-Day5Api "/api/dashboard/$($board.id)"
$savedQuestions=@($readback.dashcards | Where-Object {$null -ne $_.card_id})
$savedCredits=@($readback.dashcards | Where-Object {$null -eq $_.card_id})
if($savedQuestions.Count -ne ($cards.Count+$existingCards.Count) -or $readback.parameters.Count -ne 3 -or $savedCredits.Count -ne @($creditPlacements).Count){
 throw 'Dashboard question, credit or widget count does not match'
}
foreach($creditCard in $savedCredits){
 $expected=@($creditPlacements | Where-Object {$_.row -eq $creditCard.row})
 if($expected.Count -ne 1 -or $creditCard.col -ne 0 -or $creditCard.size_x -ne 24 -or $creditCard.size_y -ne 2 -or
    $creditCard.visualization_settings.virtual_card.display -cne 'text' -or
    $creditCard.visualization_settings.text -cne $weatherDisplayCredit -or @($creditCard.parameter_mappings).Count){
  throw 'Unexpected saved Weather attribution placement'
 }
}
foreach($actual in $savedQuestions){
 if($existingCards.id -contains $actual.id){continue}
 $planned=@($grid | Where-Object {$_.card_id -eq $actual.card_id})
 if($planned.Count -ne 1 -or (($planned[0].parameter_mappings.parameter_id | Sort-Object) -join ',') -cne (($actual.parameter_mappings.parameter_id | Sort-Object) -join ',')){
  throw "Unexpected saved routing for card $($actual.card_id)"
 }
}
"Verified dashboard $($readback.id), $($savedQuestions.Count) saved analytical questions, $($savedCredits.Count) Weather credit cards and three persisted filter definitions."

