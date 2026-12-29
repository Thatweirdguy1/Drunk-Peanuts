"""Assign whole scenes to production dates while respecting cast availability."""

from collections import Counter
from datetime import date


def assign_scenes(scenes, dates, availability, daily_limit):
    """Return scene-index assignments, unassigned indexes, and fixed-date conflicts.

    An omitted cast member is unrestricted. An empty availability set means
    unavailable throughout the production. Existing dates are kept fixed.
    """
    dates = sorted(set(dates))
    fixed_count = Counter()
    locations = Counter()
    eligible = {}
    conflicts = []

    for index, scene in enumerate(scenes):
        cast = scene['cast']
        schedule = scene['schedule']
        fixed = schedule.get('Date', '').strip()
        location = schedule.get('Location', '').casefold().strip()
        candidates = [day for day in dates if all(
            member not in availability or day in availability[member] for member in cast)]
        if fixed:
            try:
                day = date.fromisoformat(fixed)
            except ValueError:
                conflicts.append(index)
                continue
            fixed_count[day] += 1
            locations[day, location] += 1
            if day not in candidates or fixed_count[day] > daily_limit:
                conflicts.append(index)
        else:
            eligible[index] = candidates

    for index, candidates in eligible.items():
        location = scenes[index]['schedule'].get('Location', '').casefold().strip()
        candidates.sort(key=lambda day: (-locations[day, location], day))

    # Breadth-first augmenting paths can move flexible scenes to make room
    # for constrained scenes, while leaving all user-entered dates in place.
    occupants = {day: [] for day in dates}
    assigned = {}
    for index in sorted(eligible, key=lambda i: len(eligible[i])):
        queue = [index]
        via = {}
        for candidate in queue:
            for day in eligible[candidate]:
                if day in via:
                    continue
                via[day] = candidate
                if len(occupants[day]) + fixed_count[day] < daily_limit:
                    break
                queue.extend(occupants[day])
            else:
                continue
            break
        else:
            continue
        while True:
            candidate = via[day]
            occupants[day].append(candidate)
            previous = assigned.get(candidate)
            assigned[candidate] = day
            if previous is None:
                break
            occupants[previous].remove(candidate)
            day = previous

    return assigned, sorted(eligible.keys() - assigned.keys()), conflicts
