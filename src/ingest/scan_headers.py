import io, re, sys
from collections import Counter 
from pathlib import Path
import polars as pl
import zstandard as zstd

Tag = re.compile(r'^\[(\w+) "(.*)"\]\s*$')
# Header line has the names of players. For example - [White "Carlsen, Magnus"]

CLK = re.compile(r'\[%clk ([\d:.]+)\]')
#This returns the clock time left after a move

#Following is ignored/removed before moves are counted
COMMENTS = re.compile (r'\{[^}]*\}') #Commentary after move
VAR = re.compile(r'\([^()]*\)') #Variations 
MOVE_NUM = re.compile(r'\d+\.(?:\.\.)?') #Move number appearing before moves
RESULTS = {"1-0", "0-1", "1/2-1/2", "*"} #result at the end of the game file

def open_text(path):
    #Opens .pgn or .pgn.zst file and returns text
    fh = open(path, "rb")
    if path.suffix == ".zst":
        fh = zstd.ZstdDecompressor().stream_reader(fh)
    return io.TextIOWrapper(fh, encoding="utf-8", errors="replace")

def games(path):
    #This strips out the relevant tags nd moves
    
    with open_text(path) as text:
        tags, moves = {}, []
        for line in text:
            m = Tag.match(line)
            if m:
                if moves:
                    yield tags, " ".join(moves)
                    tags, moves = {}, []
                    tags[m[1]] = m[2]
                elif line.strip():
                    moves.append(line.strip())
        if tags or moves:
            yield tags, " ".join(moves)
            
def strip_var(s):
    #removes variations, it is in while loop so that even variations inside variations are removed
    while True:
        new = VAR.sub(" ", s)
        if new == s:
            return s
        s = new

def row(tags, mv, src):
    #turn a game into a row of the table
    main = strip_var(COMMENTS.sub(" ", mv))
    plain = MOVE_NUM.sub(" ", main)
    n_play = sum(1 for x in plain.split() if x not in RESULTS and not x.startswith("$")) # $ is annotations
    clks = CLK.findall(strip_var(mv))

    r = dict(tags)
    r.update(                    
        src=src,                     
        n_ply=n_play,                  # number of plies
        n_clk=len(clks),              # how many moves have a clock reading
        n_eval=mv.count("[%eval"),    # how many moves have an engine eval

        clk_w1=clks[0] if len(clks) > 0 else None,
        clk_b1=clks[1] if len(clks) > 1 else None,
    )
    return r

if __name__ == "__main__":
    src, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)

    # Accept either one file or a whole folder of monthly files.
    files = [src] if src.is_file() else sorted(src.glob("*.pgn*"))

    for p in files:
        rows, sample = [], None
        for t, m in games(p):
            rows.append(row(t, m, p.name))
            if sample is None:
                sample = m[:400]      # keep the first game's moves to look at

        df = pl.DataFrame(rows, infer_schema_length=None)
        df.write_parquet(out / f"headers_{p.name.split('.')[0]}.parquet")

        print(f"\n== {p.name}: {len(df)} games")

        print("tag coverage (% of games that have each tag):")
        for c in df.columns:
            print(f"  {c:16s} {100 * df[c].is_not_null().mean():5.1f}")

        # A game has clockcdata if at least 90% of its moves have clk readijg
        has_clocks = (df["n_clk"] / df["n_ply"].clip(lower_bound=1)) >= 0.9
        print(f"games with clocks on >=90% of plies: {100 * has_clocks.mean():.1f}%")

        # The TimeControl tag is often typed by hand, so we list the real
        # strings
        print("top TimeControl strings:")
        tcs = df["TimeControl"].to_list() if "TimeControl" in df.columns else []
        for tc, k in Counter(tcs).most_common(20):
            print(f"  {k:6d}  {tc}")

        print("sample movetext:\n ", sample)