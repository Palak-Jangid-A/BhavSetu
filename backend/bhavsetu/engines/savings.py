"""Illustrative annual savings for the business section of the pitch and website."""

from __future__ import annotations


def annual_savings(turnover: float, material_share: float, saving_pct: float,
                   avoided_losses: int = 0, avg_loss: float = 0.0) -> dict:
    material_spend = turnover * material_share
    material_saving = material_spend * saving_pct
    loss_saving = avoided_losses * avg_loss
    return {
        "material_spend": material_spend,
        "material_saving": material_saving,
        "loss_saving": loss_saving,
        "total": material_saving + loss_saving,
    }
