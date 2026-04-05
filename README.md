# 12train — SNCF Train Ticket Search Skill for Moltis

A [Moltis](https://github.com/moltis-org/moltis)-compatible skill that searches
SNCF train tickets via [12train.com](https://www.12train.com/).

## Features

- **Station autocomplete** — Resolve city names to exact SNCF station names
- **One-way & return trips** — Search outward and return journeys
- **Multiple passengers** — Up to 9 passengers per search
- **Age groups** — Baby (0-3), Child (4-11), Youth (12-25), Adult (26-59),
  Senior (60+)
- **Discount cards** — Carte Avantage Jeune/Adulte/Senior, Liberté, Famille
  Nombreuse, Militaire
- **Intermediary stations** — Route via a specific station
- **Structured JSON output** — Parsed departure/arrival times, duration, train
  type, prices

## Setup

### 1. Install dependencies

```bash
pip install requests beautifulsoup4
```

### 2. Install as Moltis skill

Copy this directory to your Moltis skills folder:

```bash
cp -r . ~/.moltis/skills/12train/
```

Or create a symlink:

```bash
ln -s "$(pwd)" ~/.moltis/skills/12train
```

Moltis will auto-detect the skill from `SKILL.md`.

## CLI Usage (standalone)

### Search stations

```bash
python scripts/12train.py stations "Paris"
```

### Search trains (one-way)

```bash
python scripts/12train.py search \
  --origin "Paris (toutes gares)" \
  --destination "Lyon (toutes gares)" \
  --date "10/04/2026" \
  --hour 8
```

### Search trains (return trip, multiple passengers)

```bash
python scripts/12train.py search \
  --origin "Paris (toutes gares)" \
  --destination "Marseille Saint-Charles" \
  --date "10/04/2026" \
  --hour 9 \
  --return-date "12/04/2026" \
  --return-hour 17 \
  --passenger adult \
  --passenger youth:avantage_jeune \
  --via "Lyon Part Dieu"
```

### Available age groups

| Name     | Age Range | Code   |
| -------- | --------- | ------ |
| `baby`   | 0-3       | Bébé   |
| `child`  | 4-11      | Enfant |
| `youth`  | 12-25     | Jeune  |
| `adult`  | 26-59     | Adulte |
| `senior` | 60+       | Senior |

### Available discount cards

| Name                | SNCF Card                   |
| ------------------- | --------------------------- |
| `avantage_jeune`    | Carte Avantage Jeune        |
| `avantage_adulte`   | Carte Avantage Adulte       |
| `avantage_senior`   | Carte Avantage Senior       |
| `avantage_week_end` | Carte Avantage Week-End     |
| `liberte`           | Carte Liberté               |
| `famille_30`        | Famille Nombreuse 30%       |
| `famille_40`        | Famille Nombreuse 40%       |
| `famille_50`        | Famille Nombreuse 50%       |
| `famille_75`        | Famille Nombreuse 75%       |
| `militaire_1`       | Carte Militaire 1ère classe |
| `militaire_2`       | Carte Militaire 2nde classe |

## License

MIT
