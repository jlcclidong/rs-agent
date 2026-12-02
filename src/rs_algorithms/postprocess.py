"""Classification post-processing.

``majority_filter`` and ``remove_small_patches`` follow
``BuildTools/RemoteSensing/PostProcessing.cpp``. Ties keep the smaller class
id because the original walks a sorted map and only replaces on a strict
greater count. Class 0 is left untouched by small-patch removal.
"""

from __future__ import annotations

from collections import deque


def majority_filter(class_map: list[int], width: int, kernel_size: int = 3) -> list[int]:
    if width <= 0 or kernel_size < 3 or kernel_size % 2 == 0 or not class_map:
        return list(class_map)
    height = len(class_map) // width
    if height <= 0 or width * height != len(class_map):
        return list(class_map)
    output = list(class_map)
    radius = kernel_size // 2
    for y in range(radius, height - radius):
        for x in range(radius, width - radius):
            counts: dict[int, int] = {}
            for ky in range(-radius, radius + 1):
                for kx in range(-radius, radius + 1):
                    value = class_map[(y + ky) * width + (x + kx)]
                    counts[value] = counts.get(value, 0) + 1
            best = class_map[y * width + x]
            best_count = 0
            for class_id in sorted(counts):
                if counts[class_id] > best_count:
                    best_count = counts[class_id]
                    best = class_id
            output[y * width + x] = best
    return output


def remove_small_patches(class_map: list[int], width: int, min_pixels: int) -> list[int]:
    if width <= 0 or min_pixels <= 0 or not class_map:
        return list(class_map)
    height = len(class_map) // width
    if height <= 0:
        return list(class_map)
    source = list(class_map)
    output = list(source)
    visited = [False] * len(source)
    neighbors = ((0, 1), (0, -1), (1, 0), (-1, 0))
    for start, current in enumerate(source):
        if visited[start]:
            continue
        if current == 0:
            visited[start] = True
            continue
        queue: deque[int] = deque([start])
        visited[start] = True
        patch: list[int] = []
        while queue:
            current_index = queue.popleft()
            patch.append(current_index)
            cx = current_index % width
            cy = current_index // width
            for dx, dy in neighbors:
                nx = cx + dx
                ny = cy + dy
                if nx < 0 or nx >= width or ny < 0 or ny >= height:
                    continue
                neighbor = ny * width + nx
                if not visited[neighbor] and source[neighbor] == current:
                    visited[neighbor] = True
                    queue.append(neighbor)
        if len(patch) >= min_pixels:
            continue
        counts: dict[int, int] = {}
        for pixel in patch:
            x = pixel % width
            y = pixel // width
            for dx, dy in neighbors:
                nx = x + dx
                ny = y + dy
                if nx < 0 or nx >= width or ny < 0 or ny >= height:
                    continue
                neighbor_class = source[ny * width + nx]
                if neighbor_class != current and neighbor_class != 0:
                    counts[neighbor_class] = counts.get(neighbor_class, 0) + 1
        replacement = current
        best_count = 0
        for class_id in sorted(counts):
            if counts[class_id] > best_count:
                best_count = counts[class_id]
                replacement = class_id
        if replacement != current:
            for pixel in patch:
                output[pixel] = replacement
    return output
