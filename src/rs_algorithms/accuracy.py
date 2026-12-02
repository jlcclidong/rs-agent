"""Confusion matrix, overall accuracy, kappa, user and producer accuracy.

Row is the predicted class and column is the reference class, matching
``AccuracyEvaluation.cpp``.
"""

from __future__ import annotations


class Accuracy:
    def __init__(self, class_count: int):
        if class_count <= 0:
            raise ValueError("class_count must be positive")
        self.class_count = class_count
        self.matrix = [[0 for _ in range(class_count)] for _ in range(class_count)]
        self.overall = 0.0
        self.kappa = 0.0
        self.total = 0
        self.correct = 0

    def add(self, truth: int, predicted: int) -> None:
        if (
            truth < 0 or truth >= self.class_count
            or predicted < 0 or predicted >= self.class_count
        ):
            return
        self.matrix[predicted][truth] += 1

    def compute(self) -> None:
        total = 0
        correct = 0
        for row in range(self.class_count):
            for column in range(self.class_count):
                total += self.matrix[row][column]
                if row == column:
                    correct += self.matrix[row][column]
        self.total = total
        self.correct = correct
        if total == 0:
            self.overall = 0.0
            self.kappa = 0.0
            return
        self.overall = correct / total
        chance = 0.0
        for index in range(self.class_count):
            row_sum = sum(self.matrix[index])
            column_sum = sum(self.matrix[row][index] for row in range(self.class_count))
            chance += row_sum * column_sum
        chance /= total * total
        if abs(1.0 - chance) < 1e-12:
            self.kappa = 0.0
        else:
            self.kappa = (self.overall - chance) / (1.0 - chance)

    def user_accuracy(self, class_id: int) -> float:
        if class_id < 0 or class_id >= self.class_count:
            return 0.0
        total = sum(self.matrix[class_id])
        if total == 0:
            return 0.0
        return self.matrix[class_id][class_id] / total

    def producer_accuracy(self, class_id: int) -> float:
        if class_id < 0 or class_id >= self.class_count:
            return 0.0
        total = sum(self.matrix[row][class_id] for row in range(self.class_count))
        if total == 0:
            return 0.0
        return self.matrix[class_id][class_id] / total


def evaluate(pairs: list[tuple[int, int]], class_count: int) -> Accuracy:
    metric = Accuracy(class_count)
    for truth, predicted in pairs:
        metric.add(truth, predicted)
    metric.compute()
    return metric
