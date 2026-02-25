=====PROFILES.JSON=====
{
  "profiles": {
    "vultr-vps": {
      "name": "Vultr VPS",
      "host": "65.20.106.224",
      "user": "root",
      "description": "Main trading bot VPS",
      "services": {
        "dashboard": {
          "name": "Squeeze Dashboard",
          "type": "gunicorn",
          "port": 5000,
          "working_dir": "/root/.openclaw/workspace/squeeze_dashboard",
          "log_file": "/root/.openclaw/workspace/logs/dashboard-monitor.log"
        },
        "bot": {
          "name": "KuCoin Trading Bot",
          "type": "cron",
          "working_dir": "/root/kucoin_trader",
          "log_file": "/root/kucoin_trader/logs/cron.log"
        },
        "scanner": {
          "name": "Squeeze Scanner",
          "type": "cron",
          "working_dir": "/root/.openclaw/workspace/squeeze_dashboard",
          "db_file": "/root/.openclaw/workspace/squeeze_dashboard/data/squeeze_scanner.db"
        }
      },
      "log_paths": {
        "bot": "/root/kucoin_trader/logs/cron.log",
        "squeeze_monitor": "/root/kucoin_trader/logs/squeeze_monitor.log",
        "dashboard_monitor": "/root/.openclaw/workspace/logs/dashboard-monitor.log",
        "bot_monitor": "/root/.openclaw/workspace/logs/bot-monitor.log",
        "trade_history": "/root/kucoin_trader/logs/trade_history.md"
      }
    }
  },
  "commands": {
    "check_dashboard": "ps aux | grep gunicorn | grep -v grep",
    "check_bot": "tail -20 /root/kucoin_trader/logs/cron.log",
    "check_memory": "free -h && echo '---' && df -h /",
    "restart_dashboard": "cd /root/.openclaw/workspace/squeeze_dashboard && pkill gunicorn; sleep 2; gunicorn -w 2 -b 0.0.0.0:5000 app:app --daemon",
    "tail_bot_logs": "tail -f /root/kucoin_trader/logs/cron.log",
    "tail_dashboard_logs": "tail -f /root/.openclaw/workspace/logs/dashboard-monitor.log",
    "system_status": "echo '=== CPU ===' && top -bn1 | head -3 && echo '=== MEMORY ===' && free -h && echo '=== DISK ===' && df -h /",
    "list_cron_jobs": "crontab -l",
    "db_stats": "sqlite3 /root/.openclaw/workspace/squeeze_dashboard/data/squeeze_scanner.db '.tables' && echo '---' && sqlite3 /root/.openclaw/workspace/squeeze_dashboard/data/squeeze_scanner.db 'SELECT COUNT(*) FROM squeezes;' && echo '---' && sqlite3 /root/.openclaw/workspace/squeeze_dashboard/data/squeeze_scanner.db 'SELECT COUNT(*) FROM squeezes WHERE status=\"active\";'"
  }
}
=====SKILL.MD=====
---
name: ssh-manager
description: Manage SSH connections and quick commands for VPS. Use when user wants to connect to VPS (65.20.106.224), check service status, tail logs, restart services, or run common commands without typing them manually. ON-DEMAND ONLY ‚Äî commands generated only when requested, no background connections.
---

# SSH Manager

Quick SSH commands and saved profiles for VPS management. ON-DEMAND ONLY ‚Äî no persistent connections, no background activity.

## Saved Profile

**Vultr VPS** (`vultr-vps`)
- Host: `65.20.106.224`
- User: `root`
- SSH Command: `ssh root@65.20.106.224`

## Available Scripts (ON-DEMAND ONLY)

### list_profiles.py
List all saved SSH profiles.

```bash
python3 scripts/list_profiles.py
```

### get_ssh_command.py
Get SSH command for a profile.

```bash
python3 scripts/get_ssh_command.py [profile_id]
# Default: vultr-vps
```

Output: `ssh root@65.20.106.224`

### get_service_command.py
Get quick command for service operations.

```bash
python3 scripts/get_service_command.py <service> <operation> [profile]
```

**Services:** dashboard, bot, scanner  
**Operations:** check, status, logs, restart, memory, system, cron, db

**Examples:**
```bash
python3 scripts/get_service_command.py dashboard check
python3 scripts/get_service_command.py bot logs
python3 scripts/get_service_command.py dashboard restart
python3 scripts/get_service_command.py bot memory
```

### list_commands.py
List all available quick commands by category.

```bash
python3 scripts/list_commands.py
```

## Quick Commands Reference

| Command | Description |
|---------|-------------|
| `check_dashboard` | Check if gunicorn is running |
| `check_bot` | Show last 20 lines of bot log |
| `check_memory` | Show memory and disk usage |
| `tail_bot_logs` | Tail bot log file (follow) |
| `tail_dashboard_logs` | Tail dashboard monitor log (follow) |
| `restart_dashboard` | Kill and restart gunicorn |
| `system_status` | Full CPU/memory/disk status |
| `list_cron_jobs` | Show all cron jobs |
| `db_stats` | Show database table stats |

## Usage

All scripts run ON-DEMAND only:

```bash
cd /root/.openclaw/workspace/ssh-manager

# Get SSH command
python3 scripts/get_ssh_command.py vultr-vps

# Get quick command
python3 scripts/get_service_command.py dashboard check
# Output: ps aux | grep gunicorn | grep -v grep

# Then run via SSH:
# ssh root@65.20.106.224 "ps aux | grep gunicorn | grep -v grep"
```

## Data Storage

Connection profiles and commands stored in:
- `references/profiles.json` ‚Äî Profile definitions and saved commands

No credentials stored ‚Äî uses SSH keys or password auth configured separately.
=====GET_SSH_COMMAND.PY=====
#!/usr/bin/env python3
"""Get quick SSH command for a profile - ON-DEMAND ONLY"""
import json
import sys
from pathlib import Path

def get_ssh_command(profile_id):
    """Generate SSH command for profile"""
    profiles_file = Path(__file__).parent.parent / 'references' / 'profiles.json'
    
    if not profiles_file.exists():
        return {"error": "No profiles file found"}
    
    try:
        with open(profiles_file, 'r') as f:
            data = json.load(f)
        
        profiles = data.get('profiles', {})
        profile = profiles.get(profile_id)
        
        if not profile:
            available = list(profiles.keys())
            return {
                "error": f"Profile '{profile_id}' not found",
                "available_profiles": available
            }
        
        user = profile.get('user', 'root')
        host = profile.get('host', '')
        
        ssh_cmd = f"ssh {user}@{host}"
        
        return {
            "profile": profile_id,
            "name": profile.get('name', profile_id),
            "ssh_command": ssh_cmd,
            "host": host,
            "user": user
        }
        
    except Exception as e:
        return {"error": str(e)}

if __name__ == "__main__":
    profile_id = sys.argv[1] if len(sys.argv) > 1 else "vultr-vps"
    result = get_ssh_command(profile_id)
    print(json.dumps(result, indent=2))
=====LIST_COMMANDS.PY=====
#!/usr/bin/env python3
"""List all available quick commands - ON-DEMAND ONLY"""
import json
from pathlib import Path

def list_commands():
    """List all saved commands"""
    profiles_file = Path(__file__).parent.parent / 'references' / 'profiles.json'
    
    if not profiles_file.exists():
        return {"error": "No profiles file found"}
    
    try:
        with open(profiles_file, 'r') as f:
            data = json.load(f)
        
        commands = data.get('commands', {})
        
        # Categorize commands
        categories = {
            "Status Checks": [],
            "Logs": [],
            "Service Management": [],
            "System Info": [],
            "Database": []
        }
        
        for cmd_name, cmd in commands.items():
            if 'check' in cmd_name or 'status' in cmd_name:
                categories["Status Checks"].append({"name": cmd_name, "command": cmd})
            elif 'tail' in cmd_name or 'log' in cmd_name:
                categories["Logs"].append({"name": cmd_name, "command": cmd})
            elif 'restart' in cmd_name:
                categories["Service Management"].append({"name": cmd_name, "command": cmd})
            elif 'db' in cmd_name:
                categories["Database"].append({"name": cmd_name, "command": cmd})
            else:
                categories["System Info"].append({"name": cmd_name, "command": cmd})
        
        # Remove empty categories
        categories = {k: v for k, v in categories.items() if v}
        
        return {
            "total_commands": len(commands),
            "commands_by_category": categories
        }
        
    except Exception as e:
        return {"error": str(e)}

if __name__ == "__main__":
    result = list_commands()
    print(json.dumps(result, indent=2))
=====GET_SERVICE_COMMAND.PY=====
#!/usr/bin/env python3
"""Get quick command for service operations - ON-DEMAND ONLY"""
import json
import sys
from pathlib import Path

def get_service_command(profile_id, service_name, operation):
    """Get command for service operation"""
    profiles_file = Path(__file__).parent.parent / 'references' / 'profiles.json'
    
    if not profiles_file.exists():
        return {"error": "No profiles file found"}
    
    try:
        with open(profiles_file, 'r') as f:
            data = json.load(f)
        
        profile = data.get('profiles', {}).get(profile_id)
        if not profile:
            return {"error": f"Profile '{profile_id}' not found"}
        
        commands = data.get('commands', {})
        
        # Map operations to command keys
        operation_map = {
            'check': f'check_{service_name}',
            'status': f'check_{service_name}',
            'logs': f'tail_{service_name}_logs' if f'tail_{service_name}_logs' in commands else 'tail_bot_logs',
            'restart': f'restart_{service_name}',
            'memory': 'check_memory',
            'system': 'system_status',
            'cron': 'list_cron_jobs',
            'db': 'db_stats'
        }
        
        cmd_key = operation_map.get(operation)
        
        if cmd_key and cmd_key in commands:
            return {
                "profile": profile_id,
                "service": service_name,
                "operation": operation,
                "command": commands[cmd_key],
                "description": get_description(operation, service_name)
            }
        else:
            # Return available commands
            return {
                "error": f"Unknown operation '{operation}'",
                "available_operations": list(operation_map.keys()),
                "available_commands": list(commands.keys())
            }
        
    except Exception as e:
        return {"error": str(e)}

def get_description(operation, service):
    descriptions = {
        'check': f'Check {service} status',
        'status': f'Check {service} status',
        'logs': f'Tail {service} logs',
        'restart': f'Restart {service}',
        'memory': 'Check memory and disk usage',
        'system': 'Full system status',
        'cron': 'List cron jobs',
        'db': 'Database statistics'
    }
    return descriptions.get(operation, f'{operation} {service}')

if __name__ == "__main__":
    if len(sys.argv) < 3:
        print(json.dumps({
            "error": "Usage: python3 get_service_command.py <service> <operation> [profile]",
            "example": "python3 get_service_command.py dashboard check vultr-vps"
        }, indent=2))
        sys.exit(1)
    
    service = sys.argv[1]
    operation = sys.argv[2]
    profile = sys.argv[3] if len(sys.argv) > 3 else "vultr-vps"
    
    result = get_service_command(profile, service, operation)
    print(json.dumps(result, indent=2))
=====LIST_PROFILES.PY=====
#!/usr/bin/env python3
"""List saved SSH profiles - ON-DEMAND ONLY"""
import json
from pathlib import Path

def load_profiles():
    """Load SSH profiles from references"""
    profiles_file = Path(__file__).parent.parent / 'references' / 'profiles.json'
    
    if not profiles_file.exists():
        return {"error": "No profiles file found"}
    
    try:
        with open(profiles_file, 'r') as f:
            data = json.load(f)
        return data.get('profiles', {})
    except Exception as e:
        return {"error": str(e)}

if __name__ == "__main__":
    profiles = load_profiles()
    
    # Format for display
    result = []
    for profile_id, profile in profiles.items():
        if isinstance(profile, dict):
            result.append({
                "id": profile_id,
                "name": profile.get('name', profile_id),
                "host": profile.get('host', 'N/A'),
                "user": profile.get('user', 'root'),
                "description": profile.get('description', '')
            })
    
    print(json.dumps(result, indent=2))
=====SSH_MANAGER_SKILL_FILE=====
PK    ¨πP\R î÷$  W
     ssh-manager/SKILL.mdùV€n7}ﬂØƒ/∂†ãÎ∂yÇ†Üú6@„K´8@QµKIåW‰Ü‰J‡á~Dæ0_“3‰^$9pÌ˙≈⁄·‹ÁÃ•◊Î%Z¨‰êú[ˆVBãÖ¥I&]jU·ï—C∫DèﬂRj¥ñ)ì	ù—ÁR•w†Æ ò9öKn∆}∫uí6K©©t““FhÔ»õZúÇçé_˛‹?;Ìˇp˙≤vˆ”Ió“•Ñ:à¨U*…y·K◊%/TNπY‡ßï Z_≥Äã∂‘¡£[O6 /M	K€BÈ˘•\^JëÁ€>]_ı.ﬁ\û_]‡◊ªøË€?_[…Ö‘“
/32:ﬂ∆(¨¸\¬≤Ã∫§ÕDz∑∞¶D¸;˘Ë'=§29
y∫¨Úò¸SW‡º9±ÜÅ¬öπ eì7äÈ_IÌøÎ#l“:O¥ﬂµ}Ëñ y≠¸∂‡P0vç%IßÛ°Ã}0ÿÈ–ÒtÕ_Ωu·¶'IèﬁÁá4›´ÃtT‘ÇnçÒ¸…çbD†:ƒ/øà±ıÛ5 'f9  ÂËx?¥f;¢aMÍåÙãmÚBΩ™d±≈Ê9I¶”ÈL∏eRlQh˝#Eº∫¡5`å“O‡Ë§*ø˝&˝nmBDmÂ#U—ﬂï‘DeÇ9»ÎêöÏFGÆK_î˛ÒîUÆFà∫ª◊q¡·∫]L¡∏çP|‹ÛöÈUE{MØ5Øõò>Fﬂ;ùq’vC 'É˙ô=13æx¥D‡ªn\aŒ–’›¶ù˜:πK+π2vãÁ-`Ω¬∞Fw)õ±Ω7_ƒ™»ÉΩÁF‘∏Õ?U°üo¶
Ë9ÜbË-BvÎ9±◊¢i¢Éâ;€RäaµÄûˇjä]≈ïIä„iTk˚SŒ•ï:≈î∏Ø©t07€ÄÓì˚^˝◊˛
_êôÜdOö¨L!=
C]ÕiQjï´I9ûŸöÛé2¬Ï„•ŸP.¯Ÿ)2¢1ÕºÆÀ.Ã^#?√tÕîª√Ê·•¯yÅ∞˙	WñﬁÛF©U2¬ÈxnÚ‹lNvö ˆ≈⁄äc·(èd%˚ÚˆÛª‚BÍ)m>ÇLƒˇ$v	ÛˇZÇts;àëBTÒ9Jƒ™¢]&üÃÃ5â`º0ïò9≥Y–€Úd¬ Eb∑2®¬#X∑ú∑$9Á¡[l^∞ÌÃÊµ8l±ñf4‡A6ËcrË4õ¡∆ÿ;WàTvo
L≈Éy˚îπ⁄ŒœJ~Ø˛Ô48¢zX»Â‰eae±Sí¯›[áˇl˚}8êâµƒ¥ÔqzÒ$•/ö.º@5h(ÖÃèöΩﬁ"‹Uó:pb!*=ƒ"÷™ûuÉfÌ}rFO√…Pm} ‰\≠Õ·wj≠2IÆpúA)Ó
%Ú∆k¿ÁB—Ó‰÷ÒπUÁPa\•_Ú2Wãíπù,_N∏∞íPK    †πP\{∏l°ª  M	  $   ssh-manager/references/profiles.json≈V]o⁄0}ÁW\Â°lSR∫ˆ°àóQ¶MmU⁄Nì*EécàGß∂C◊u˝Ô≥C>°0Ë&MêÔΩ9◊ÁúÀO- +|¬B*≠x“gôß°hûT!åqDıŸ∫5I∏Ω[˚E*‡Rô‘Òë›uÏÁÿÓvﬂWÈTRa“ÇsUE}*â`âb<6…f1(Å}O¡„™ŸA#Ã°ı,èc·7¬µªéÔSJR8-˜ÎeÍ1… ¶iÃq3õpaX9é”à?p1”ót}ñ±ÍZõ'4&!~Ëò¥L0°πËÓ˙/w˘‘5¬o—U≤S"†à«LqaÎ∞UÇ=W∏ññnùgÈÄkëØsë?‘‹h»A_í‚E ≥îh8◊x¶˝˝µFÒÇîi≥ûá$8é≥πŸËÏ8/˚"ØŒ˜∂∞nC˚®pŒ⁄æWS†µ§D&eÇU∞4˙õ∑∑.iﬁ8ü°çœ/’.CïîV¡v‚ÊËÓ ß´◊eD‹ÄIù{‹H≥QiG~·ƒ¬Ûô9aE8ˆk;íîÃ‹˙≤	8˝ø`*h≈R)Œhû}Á˜ÃüœmTòÖÄ∫lÎg˛xD£ú·DP
(ÄΩ=†$‡–FµÕ…üòpßxNP©∞PÕãvòbÉöÃXñ{ C™)v{kÙ ]@8vˆ:1kpíúË7 ‰c}ı‚«ôÒ7Z∏Ük%»d{=2Ñj*_∆y’hZÚQ*πZ7ïf†Å˚˝>.o@gB+ÆyyÒÅˆ;†ÿtXôajG√—≈’∑≤|≈0Ss˙y|VV,9Í!um˜;˜d±ﬁˆ ÖEç^KÊöYVﬁáL—√]ú]∑ü†mÎ>˙/B{uæ˛iõÒÀppÉãõÛÎ7Ôﬁ¬«´ã‰Ö≤˜_ª√◊O√´!,¶†ga¢ÿúﬁYΩ∂Ÿœ≠Á÷oPK    †πP\@¸Æn‡  2  $   ssh-manager/scripts/list_profiles.py}SMo€0Ω˚WpÓ¡6‡⁄¿vêCÅ∂ÿ°ÀÙ4É†FÚ¢¬ñâÓ˘Ô£‰$˛h0lK‰{||îo>’Ωwıã“µ‘o`˜∏3˙Kí¶ÈìÚûøIœœ_¡:”®Vz∏ÖÔõ€˚áowõ{˙z˙I©âÍ¨qØﬁË§q¶Àq◊™8~–6IÑl†5\∞3W^¨†™—˘ºN‰q≤ëNÍ≠Ù°L»=«Yx¬:RÁ,Ó+*À)O/®!≤∞=√´†5ãåÒ°–ÁÏï|'.*√r{ß·êJÁåKWênÃDrê‘ò^ãÙ8R£€èÓ¿X©ÛY©íÑfp‚s√9u‘V¡ªº)ñbBJıGb~i.+·pÚ‰˚VZÑá¯RFáÚ?˝xtπ,éIBÜ0¶yGÆ¬z)cWö±t5i[åtl¸çÎ8í%ÑÚ∂Â˚d®Í˚	˙Îw‹á¯âÄ)QûøAÈKùJ°Ïf£ Å +Ìë”pœnñTgã≈‹√°\≈-Ÿ.Ú√,Øü‘˘D¿«å`ƒò3∏Œ≤rÇ+Æ w∆„ŒòmÍªÏ¶˜“-1·,`ú1x$§ﬂ:gºƒNBÅ"+fË„db÷)çyºl¢Ô¨œÎJöÑ†ˇi˝π(íPK    †πP\[Ì∆  k  *   ssh-manager/scripts/get_service_command.pyçVﬂo⁄:~ÁØ8KíHîjÎ*ïÆ÷m/[7MwW≤LbJFg∂aEàˇ}«é€¿•À€üèœœœæzs≥ë‚fQµ7¨›B∑S+ﬁﬁéí$˘ƒ¸⁄T≈
ﬁ4¥-a…H&∂U¡ÄwLPUÒV¬5|}º~¯Âü«î>ˇá{GU”q°‡ß‰≠ìÂNéñÇ7–Qµ™´ÿ˘o8çJ∂Ñg¶à’OÏôY'¯≤™© ±;õ¥¥acoA>~÷‰ã∆j”4÷jïDˇ¬Ãÿê3"$ütT∞VŸ?∏ÅT∞%Cπ`2’C∑}¢˝KçFÛS-°Â*÷>a/ïT2≥VÍO0µ-Ï&…íG>lc“ío⁄29x’JÏºÇﬂïZiß⁄,:jåÜ¶9P‘·±˙+©¢Ë•∂vRsZfÀ|X´
q>¡ddÉ£Èˆá‹Ã˘Ñx±ﬂÒŸ'Œ.ìoˆ§tÔïR£"Ù;≤Œ¶UFÊπ…ﬁº”MWÖva©*>‘«öa=:‡ !nò¡>r!-V¨Xßhz/ë}Xâát£•¢j#ˇ^ÛÁ¨hUaâY‘ÒΩ∏‹˙∞Zb`v¡U8:P0¥P(s¶ï_1±a;‹`≤„cøwR±F£zâÿ@¡
Å=É†€ÇË˘…'®r°1Â¬(ëÈ∞xÆ4öí`61mQMâxí8›áQu[uA89àÊ˘Jé&ıóÿ2∆‚ËÍfcå∞à…NÅûØ¶ﬁß38k'¢ú≈O÷ã˘t…d!™ŒÍ’dÃ¯H≈<õGz|Ùuù≈·πÇÔ}ÄË´è.∞¡ùUFœ?⁄uÀ∑ﬁy‰äA>§…ÔÜSâÔw‘•´,ãÎBw~ñÁu8Àù7võˇ'*F`/Î|0⁄v$dvÅ˝•À˛ºú{ë 1V¿VÔµÆ∑p“ê!WΩòÍ_SÄ<"ôà`æ˜≤Gá@œ+˝·˝ÿtcY…5l$}fëπ≈|‹‘5Ù√3ñ:é˘åπ=Ä#é±¸ÚÄW…Ç"cjà≠
K5}Jm™¬P«¨2FÉ¬ºÃG#‰bzàòÕ !X}UKH2uèÖopÙaB≈Û6á;∏ıU“â™Uôπ±ÀM”…,Óˇt¯°c4u∑so®I∑É;;wwÉπ˜dÈj~‘P	{°Mg-yEqIÂj¡©@˛4)‹nj%Æ∑ùL<eèëSK|IÕﬁç£˝∆ßë ﬁÊ˛ï„l3payz;7+û	ÇµwÛ5Æ‹ŒO„{∑˝ıòis-qu\xÖ=æ>Gg”’´ã<ˇPK    †πP\3ør@  i  &   ssh-manager/scripts/get_ssh_command.py}TMo€0Ω˚Wp⁄¡6ê8ËvêaZlá-+–”PÇ”çV[Ú$9k¯øèR¸'Eu∞$Íë||¶Ù˛›¢±f±ëjÅjı¡Ì¥˙1∆æ¢Éøç‹>√√√7ÿÍ™*áBP]»a?◊Û€ª_÷∑¥˙˛ã‹"Y’⁄8¯cµÍ◊ˆ`£¬Ë
j·v•‹@gøßmÂX¿:nÌéwií.óy∫åÄF §–áW|:∞OÓ°›÷Ú@q≤$<Ï8O≥ZTÆõ`±¡iΩE˚mÔû˘
‚1|dJªiÙ_§u6ÈH˙a–5F¡ë°1⁄∞%∞µú P*t£r÷é°ù9å˛I∑]£J&©fD4NAPåÎG.ú†*=€¨‘"Oät8ÅU¿g§w2Tœ‡ÿ¶óXÇRx¯Ÿ/πé?gJPÏÖ,≈&D,IÆ°ÆÏ§]:A˜˙Må°zAvﬂ1åè#©6N⁄ŒÆΩºOO°„ﬂ^◊◊X4£ '˘º-ˆøEkèEÏ¥uóPoÛ–¯ÈB€W9πå÷pÙq€œGÔ”≤k¸´±˛,aîd™S¢:;?Û6"vˆo/úŒ.%˘v\/0û)˙È‚ƒóB'~.‘≈ó-÷Ó¬$µÚéo\'ÎLÇiE‘rú{˛ú√jåÛJH≈9[ûøT)KP&Ã”˛ÒÊ∑o’í.WoJ·‹ ñÅÌõ“ô˘æ∂'ŸZ2ê˚ØSóK*óÑò7UmììÁ§ ÈëY}†ˇPK    †πP\åA°r    $   ssh-manager/scripts/list_commands.py•UMo€0Ω˚WpÓ¡6ê:¿v+ê√–ˆ0†ÌÜı4Ö†ÿt¢≈ñ<Iˆö˘Ô£€âìlCWlI$?$]ºõ6FOÁBNQ∂PØÌR…AÜw¬X‡e	ºÂ¢‰Û·G#≤d™™∏Ã\¬ÁáÀõ€˚è74ª˚FFÅ®j•-|7JÖV‘‹.K1áNÖñAêc%·≥+NÆ†qË◊Û¡õwµVÖ(—0˜Öôåô_1ñ§5◊(m˜É)D§yÜ&rÀﬁ<u#èË?¢ ©Ï=≈‚2psC£m¥ÑMàZ+^A¯†#î
’»<‹Ó°≠^Ô~
ªU£åGÆ&D4JÄ∆^◊çú[NQ:∂i©x… &CEf^?]†ç£~3ö¿f{∆ËÆπ≈Ö“‚{»NÜt3¢>Zn◊KÃVÜrÙ<+‹©≈Ÿ˝G‘≠»Óπ‰¨®Bgµ÷∆büd°Œâo(¬97ËeÉh{`°4dUŒ$Ø(ø4!á@SA>F•uÉ∫  \Xë◊ÌåÅÄ"„ÉÌèm«Y{: “s k™zoBgJ‰˜‘¬é‘nÛ†Vn`ÈHY:ÇßúJµx!_ï7Ú–Hy–ˆ5i8≠˘9‰ÛW∏∫ÂNÕøB<hÿˇrsp&øb•Z¨jª>pÚásπ∫Ç÷˜˘jBóîA‹7∏ÎÈˆÃÈËo≤Ò·≤ Úr∏ïâhI7UøLéNbøœÊk÷9^ªÿNY˘«ók∑˛'ît˜˛Âí5V«òlÉÄba>ôå¡l!cí±pgL›ŸîñsÙ∂táê6ˆiﬁTµâw⁄J[N]9{ü$¡oPK    ¨πP\R î÷$  W
             §Å    ssh-manager/SKILL.mdPK    †πP\{∏l°ª  M	  $           §ÅV  ssh-manager/references/profiles.jsonPK    †πP\@¸Æn‡  2  $           ÌÅS  ssh-manager/scripts/list_profiles.pyPK    †πP\[Ì∆  k  *           ÌÅu	  ssh-manager/scripts/get_service_command.pyPK    †πP\3ør@  i  &           ÌÅÉ  ssh-manager/scripts/get_ssh_command.pyPK    †πP\åA°r    $           ÌÅ  ssh-manager/scripts/list_commands.pyPK      ‰  ª    