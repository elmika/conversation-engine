"""Learning — the learning platform layer (ADR 0011).

Sits above Chat and Identity and below School (not built). Its rings: domain (pure rules),
application (the orchestrator Chat calls through LearningFlowPort, the close-triggered actions,
Session storage over Chat's UnitOfWork port) and infra (file adapters).
"""
