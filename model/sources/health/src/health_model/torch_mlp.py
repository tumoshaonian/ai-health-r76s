from __future__ import annotations

import torch
from torch import nn


class TabularRiskMLP(nn.Module):
    def __init__(
        self,
        medians: torch.Tensor,
        means: torch.Tensor,
        scales: torch.Tensor,
        hidden_sizes: tuple[int, int] = (32, 16),
    ) -> None:
        super().__init__()
        self.register_buffer("medians", medians.reshape(1, -1))
        self.register_buffer("means", means.reshape(1, -1))
        self.register_buffer("scales", scales.reshape(1, -1))
        input_dim = int(medians.numel()) * 2
        self.network = nn.Sequential(
            nn.Linear(input_dim, hidden_sizes[0]),
            nn.ReLU(),
            nn.Linear(hidden_sizes[0], hidden_sizes[1]),
            nn.ReLU(),
            nn.Linear(hidden_sizes[1], 1),
        )

    def logits(self, features: torch.Tensor) -> torch.Tensor:
        missing = torch.isnan(features)
        imputed = torch.where(missing, self.medians, features)
        standardized = (imputed - self.means) / self.scales
        combined = torch.cat((standardized, missing.to(features.dtype)), dim=1)
        return self.network(combined).squeeze(1)

    def forward(self, features: torch.Tensor) -> torch.Tensor:
        return torch.sigmoid(self.logits(features))
