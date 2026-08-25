"""Local composition root for the Agent Harness domain graphs.

The service owns wiring only.  Graphs retain their own state machines and
side-effect boundaries; this module neither executes tools nor reimplements
investigation, warehouse, or worker behavior.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Protocol, runtime_checkable

from .context import ContextSnapshot
from .investigation import InvestigationGraph, InvestigationPlanner
from .journal import InMemoryRunJournal
from .persistence import RunVersionManifest, SQLiteRunStore
from .tools import CapabilityGrant, ToolGateway
from .verification import BoundedVerificationLoop, VerifierRegistry
from .warehouse_build import (
    CustomTestRunner,
    SourceMaterializer,
    WarehouseBuildGraph,
)
from .workers import ActivationPolicy, SpecialistWorkerPool, WorkerCoordinator


class HarnessServiceConfigurationError(ValueError):
    """The composition root received an incomplete or incompatible wiring."""


class InvestigationGraphUnavailableError(RuntimeError):
    """No Investigation graph factory was supplied to the local composition root."""


@runtime_checkable
class InvestigationGraphFactory(Protocol):
    """Adapter for the Investigation graph's explicit constructor contract.

    The graph module may evolve independently, so its constructor is kept at
    this narrow composition boundary instead of being duplicated by callers.
    """

    def __call__(
        self,
        *,
        gateway: ToolGateway,
        grant: CapabilityGrant,
        planner: InvestigationPlanner,
        journal: InMemoryRunJournal,
        verifier_registry: VerifierRegistry,
        verification_loop: BoundedVerificationLoop,
        run_store: SQLiteRunStore | None,
        context_snapshot: ContextSnapshot | None,
        version_manifest: RunVersionManifest | None,
    ) -> object:
        ...


@dataclass(frozen=True, slots=True)
class AgentHarnessServiceConfig:
    """Dependencies for one local, single-process Harness composition root.

    ``planner`` intentionally stays structural: planner implementations belong
    to the Investigation module and the service must not take ownership of that
    domain type.  Persistent run metadata is all-or-nothing so resume metadata
    cannot silently diverge from a durable state store.
    """

    gateway: ToolGateway
    grant: CapabilityGrant
    planner: InvestigationPlanner
    journal: InMemoryRunJournal
    verifiers: VerifierRegistry
    verification_loop: BoundedVerificationLoop
    run_store: SQLiteRunStore | None = None
    context_snapshot: ContextSnapshot | None = None
    version_manifest: RunVersionManifest | None = None
    investigation_graph_factory: InvestigationGraphFactory | None = None
    warehouse_custom_tests: Mapping[str, CustomTestRunner] = field(default_factory=dict)
    warehouse_source_materializer: SourceMaterializer | None = None
    workers_enabled: bool = False
    worker_pool: SpecialistWorkerPool | None = None
    worker_activation_policy: ActivationPolicy | None = None
    worker_max_parallelism: int = 4

    def __post_init__(self) -> None:
        if not isinstance(self.gateway, ToolGateway):
            raise HarnessServiceConfigurationError("gateway must be a ToolGateway")
        if not isinstance(self.grant, CapabilityGrant):
            raise HarnessServiceConfigurationError("grant must be a CapabilityGrant")
        if not isinstance(self.planner, InvestigationPlanner):
            raise HarnessServiceConfigurationError(
                "planner must satisfy InvestigationPlanner"
            )
        if self.grant.project_id != (
            self.context_snapshot.project_id
            if self.context_snapshot is not None
            else self.grant.project_id
        ):
            raise HarnessServiceConfigurationError(
                "grant and context snapshot must reference the same project"
            )
        if not isinstance(self.journal, InMemoryRunJournal):
            raise HarnessServiceConfigurationError("journal must be an InMemoryRunJournal")
        if not isinstance(self.verifiers, VerifierRegistry):
            raise HarnessServiceConfigurationError("verifiers must be a VerifierRegistry")
        if not isinstance(self.verification_loop, BoundedVerificationLoop):
            raise HarnessServiceConfigurationError(
                "verification_loop must be a BoundedVerificationLoop"
            )
        persistent_dependencies = (
            self.run_store,
            self.context_snapshot,
            self.version_manifest,
        )
        if any(value is None for value in persistent_dependencies) and any(
            value is not None for value in persistent_dependencies
        ):
            raise HarnessServiceConfigurationError(
                "run_store, context_snapshot, and version_manifest must be supplied together"
            )
        if self.run_store is not None and not isinstance(self.run_store, SQLiteRunStore):
            raise HarnessServiceConfigurationError("run_store must be a SQLiteRunStore")
        if self.context_snapshot is not None and not isinstance(
            self.context_snapshot, ContextSnapshot
        ):
            raise HarnessServiceConfigurationError(
                "context_snapshot must be a ContextSnapshot"
            )
        if self.version_manifest is not None and not isinstance(
            self.version_manifest, RunVersionManifest
        ):
            raise HarnessServiceConfigurationError(
                "version_manifest must be a RunVersionManifest"
            )
        if self.investigation_graph_factory is not None and not isinstance(
            self.investigation_graph_factory, InvestigationGraphFactory
        ):
            raise HarnessServiceConfigurationError(
                "investigation_graph_factory must satisfy InvestigationGraphFactory"
            )
        if not isinstance(self.warehouse_custom_tests, Mapping):
            raise HarnessServiceConfigurationError("warehouse_custom_tests must be a mapping")
        if not all(
            isinstance(name, str) and name and callable(runner)
            for name, runner in self.warehouse_custom_tests.items()
        ):
            raise HarnessServiceConfigurationError(
                "warehouse_custom_tests must map non-empty names to callable runners"
            )
        object.__setattr__(
            self,
            "warehouse_custom_tests",
            MappingProxyType(dict(self.warehouse_custom_tests)),
        )
        if self.warehouse_source_materializer is not None and not isinstance(
            self.warehouse_source_materializer, SourceMaterializer
        ):
            raise HarnessServiceConfigurationError(
                "warehouse_source_materializer must satisfy SourceMaterializer"
            )
        if type(self.workers_enabled) is not bool:
            raise HarnessServiceConfigurationError("workers_enabled must be a bool")
        if self.worker_pool is not None and not isinstance(
            self.worker_pool, SpecialistWorkerPool
        ):
            raise HarnessServiceConfigurationError("worker_pool must be a SpecialistWorkerPool")
        if self.worker_activation_policy is not None and not isinstance(
            self.worker_activation_policy, ActivationPolicy
        ):
            raise HarnessServiceConfigurationError(
                "worker_activation_policy must be an ActivationPolicy"
            )
        if type(self.worker_max_parallelism) is not int or self.worker_max_parallelism <= 0:
            raise HarnessServiceConfigurationError(
                "worker_max_parallelism must be a positive integer"
            )
        if self.workers_enabled and self.worker_pool is None:
            raise HarnessServiceConfigurationError(
                "worker_pool is required when workers_enabled is true"
            )


class AgentHarnessService:
    """Explicit local graph factory with no Redis, process-global registry, or I/O.

    Callers own the lifetime of injected dependencies.  In particular, the
    service never closes a shared ToolGateway or SQLiteRunStore.
    """

    def __init__(self, config: AgentHarnessServiceConfig) -> None:
        if not isinstance(config, AgentHarnessServiceConfig):
            raise TypeError("config must be an AgentHarnessServiceConfig")
        self._config = config

    @property
    def config(self) -> AgentHarnessServiceConfig:
        """Expose immutable wiring for inspection without opening any dependency."""
        return self._config

    @property
    def workers_enabled(self) -> bool:
        """Whether this local service is allowed to create a worker coordinator."""
        return self._config.workers_enabled

    def build_investigation_graph(self) -> object:
        """Construct one Investigation graph from the shared local dependencies."""
        factory = self._config.investigation_graph_factory
        if factory is None:
            return InvestigationGraph(
                gateway=self._config.gateway,
                grant=self._config.grant,
                planner=self._config.planner,
                journal=self._config.journal,
                verifier_registry=self._config.verifiers,
                verification_loop=self._config.verification_loop,
                run_store=self._config.run_store,
                context_snapshot=self._config.context_snapshot,
                version_manifest=self._config.version_manifest,
            )
        return factory(
            gateway=self._config.gateway,
            grant=self._config.grant,
            planner=self._config.planner,
            journal=self._config.journal,
            verifier_registry=self._config.verifiers,
            verification_loop=self._config.verification_loop,
            run_store=self._config.run_store,
            context_snapshot=self._config.context_snapshot,
            version_manifest=self._config.version_manifest,
        )

    def build_warehouse_graph(self) -> WarehouseBuildGraph:
        """Construct a fresh warehouse graph with code-controlled write boundaries."""
        return WarehouseBuildGraph(
            custom_tests=self._config.warehouse_custom_tests,
            source_materializer=self._config.warehouse_source_materializer,
        )

    def build_worker_coordinator(self) -> WorkerCoordinator:
        """Create optional specialists only after explicit local enablement."""
        if not self._config.workers_enabled:
            raise HarnessServiceConfigurationError(
                "workers are disabled; set workers_enabled=true to construct a coordinator"
            )
        assert self._config.worker_pool is not None
        return WorkerCoordinator(
            pool=self._config.worker_pool,
            gateway=self._config.gateway,
            activation_policy=self._config.worker_activation_policy,
            max_parallel_workers=self._config.worker_max_parallelism,
        )


__all__ = [
    "AgentHarnessService",
    "AgentHarnessServiceConfig",
    "HarnessServiceConfigurationError",
    "InvestigationGraphFactory",
    "InvestigationGraphUnavailableError",
]
