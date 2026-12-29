"""Independent route checks for the local browser benchmark."""
import sys
from collections import deque
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals"))
from browser_game_bench import MAP, MOVES, PATROL, GameState, positions  # noqa: E402


def solve(scenario):
    start = positions("S")[0]
    gems = frozenset(positions("G"))
    goal = positions("E")[0]
    queue = deque([((start, gems, 0), [])])
    visited = {(start, gems, 0)}
    while queue:
        (p, remaining, turn), path = queue.popleft()
        if p == goal and not remaining:
            return path
        for direction, (dx, dy) in MOVES.items():
            q = p[0] + dx, p[1] + dy
            if MAP[q[1]][q[0]] == "#":
                continue
            next_turn = (turn + 1) % len(PATROL) if scenario == "patrol" else 0
            if scenario == "patrol" and q in (PATROL[turn], PATROL[next_turn]):
                continue
            next_state = q, remaining - {q}, next_turn
            if next_state not in visited:
                visited.add(next_state)
                queue.append((next_state, [*path, direction]))
    raise AssertionError("Unsolvable benchmark")


@pytest.mark.parametrize("scenario", ["route", "patrol"])
def test_maze_has_verified_hazard_free_solution(scenario):
    game = GameState(scenario)
    route = solve(scenario)
    assert 20 <= len(route) <= 60
    for step in route:
        game.move(step)
    assert game.done and not game.remaining and game.hits == 0 and game.invalid == 0
    assert game.completed_at is not None


def test_invalid_move_does_not_unlock_exit():
    state = GameState("route")
    state.move("up")
    assert state.invalid == 1 and not state.done and len(state.remaining) == 3


def test_reflex_target_expires_without_player_action(monkeypatch):
    import browser_game_bench as bench

    clock = [100.0]
    monkeypatch.setattr(bench.time, "monotonic", lambda: clock[0])
    state = bench.ReflexState()
    state.start()
    assert state.snapshot()["target"] == state.targets[0]
    state.hit(state.targets[0])
    state.hit(state.targets[0])
    assert state.hits == 1 and state.invalid == 1
    clock[0] += 12.1
    assert state.snapshot()["round"] == 2
    state.hit(state.targets[2])
    assert state.hits == 2
    clock[0] = 136.0
    result = state.snapshot()
    assert result["done"] and not result["win"] and result["target"] is None


def test_replica_only_wins_when_every_tile_matches():
    from browser_game_bench import ReplicaState

    state = ReplicaState()
    for i, color in enumerate(state.reference[:-1]):
        if color:
            state.paint(i, color)
    assert state.done and 36 - len(state.remaining) == 36
    assert state.completed_at is not None
