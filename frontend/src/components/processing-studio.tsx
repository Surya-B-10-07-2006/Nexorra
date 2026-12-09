import { Canvas, useFrame } from "@react-three/fiber";
import { Pause, Play } from "lucide-react";
import { useMemo, useRef, useState } from "react";
import * as THREE from "three";
import {
  estimateRemainingMs,
  formatElapsed,
  mapJobToStudioStageIndex,
  STUDIO_STAGES,
} from "@/lib/gpu-flow";
import { useTheme } from "@/lib/theme";

function StudioScene({
  stageIndex,
  paused,
}: {
  stageIndex: number;
  paused: boolean;
}) {
  const groupRef = useRef<THREE.Group>(null);
  const scanRef = useRef<THREE.Mesh>(null);
  const ringRef = useRef<THREE.Mesh>(null);
  const pointsRef = useRef<THREE.Points>(null);

  const particlePositions = useMemo(() => {
    const count = 240;
    const arr = new Float32Array(count * 3);
    for (let i = 0; i < count; i++) {
      const phi = Math.acos(1 - (2 * (i + 0.5)) / count);
      const theta = Math.PI * (1 + Math.sqrt(5)) * i;
      const r = 0.72 + (i % 5) * 0.03;
      arr[i * 3] = r * Math.sin(phi) * Math.cos(theta);
      arr[i * 3 + 1] = r * Math.cos(phi);
      arr[i * 3 + 2] = r * Math.sin(phi) * Math.sin(theta);
    }
    return arr;
  }, []);

  useFrame((state, delta) => {
    if (paused) return;
    const t = state.clock.elapsedTime;
    if (groupRef.current) {
      groupRef.current.rotation.y += delta * 0.45;
      groupRef.current.position.y = Math.sin(t * 1.4) * 0.04;
    }
    if (scanRef.current) {
      scanRef.current.position.y = Math.sin(t * 2.2) * 0.65;
    }
    if (ringRef.current) {
      ringRef.current.rotation.z += delta * 0.9;
      ringRef.current.rotation.x = Math.sin(t * 0.8) * 0.35;
    }
    if (pointsRef.current) {
      pointsRef.current.rotation.y -= delta * 0.25;
    }
  });

  const showPlane = stageIndex <= 2;
  const showPoints = stageIndex >= 1 && stageIndex <= 4;
  const showWireframe = stageIndex >= 3 && stageIndex <= 5;
  const showSolid = stageIndex >= 5;
  const showScanRing = stageIndex === 0 || stageIndex === 6;

  return (
    <group ref={groupRef}>
      {showPlane ? (
        <mesh rotation={[0, 0.25, 0]}>
          <planeGeometry args={[1.2, 1.2]} />
          <meshStandardMaterial
            color={stageIndex === 0 ? "#38bdf8" : "#2dd4bf"}
            transparent
            opacity={0.22}
            side={THREE.DoubleSide}
          />
        </mesh>
      ) : null}

      {showPoints ? (
        <points ref={pointsRef}>
          <bufferGeometry>
            <bufferAttribute attach="attributes-position" args={[particlePositions, 3]} />
          </bufferGeometry>
          <pointsMaterial color="#5eead4" size={0.035} sizeAttenuation transparent opacity={0.85} />
        </points>
      ) : null}

      {showWireframe ? (
        <mesh>
          <icosahedronGeometry args={[0.68, 2]} />
          <meshStandardMaterial color="#38bdf8" wireframe transparent opacity={stageIndex === 4 ? 0.8 : 0.45} />
        </mesh>
      ) : null}

      {showSolid ? (
        <mesh>
          <icosahedronGeometry args={[0.66, 2]} />
          <meshStandardMaterial
            color={stageIndex >= 6 ? "#14b8a6" : "#f43f5e"}
            roughness={0.32}
            metalness={0.12}
          />
        </mesh>
      ) : null}

      {showScanRing ? (
        <mesh ref={ringRef}>
          <torusGeometry args={[0.92, 0.015, 12, 48]} />
          <meshBasicMaterial color="#2dd4bf" transparent opacity={0.75} />
        </mesh>
      ) : null}

      {stageIndex <= 2 ? (
        <mesh ref={scanRef}>
          <boxGeometry args={[1.35, 0.025, 0.04]} />
          <meshBasicMaterial color="#5eead4" transparent opacity={0.85} />
        </mesh>
      ) : null}
    </group>
  );
}

export function ProcessingStudio({
  stage,
  percent,
  status,
  elapsedMs,
  error,
}: {
  stage: string;
  percent: number;
  status: string;
  elapsedMs: number;
  error?: string;
}) {
  const { resolvedTheme } = useTheme();
  const [paused, setPaused] = useState(false);
  const bg = resolvedTheme === "dark" ? "#0e0e12" : "#eef2f6";
  const stageIdx = mapJobToStudioStageIndex(stage, percent);
  const etaMs = estimateRemainingMs(elapsedMs, percent);

  return (
    <div className="relative flex h-full w-full flex-col justify-between overflow-hidden rounded-xl">
      <div className="relative flex-1 min-h-[260px]">
        <Canvas camera={{ position: [0, 0.4, 2.7], fov: 42 }} dpr={[1, 1.5]} gl={{ antialias: true }}>
          <color attach="background" args={[bg]} />
          <ambientLight intensity={0.65} />
          <directionalLight position={[3, 4, 3]} intensity={1.2} />
          <StudioScene stageIndex={stageIdx} paused={paused} />
        </Canvas>

        <div className="absolute top-3 left-3 right-3 flex flex-wrap items-center justify-between gap-2">
          <div className="rounded-lg bg-surface/85 px-3 py-1.5 text-xs backdrop-blur">
            <span className="font-semibold text-fg">{STUDIO_STAGES[stageIdx]}</span>
            <span className="ml-2 text-muted">
              {stage || "queued"} · {percent}% · {status || "queued"}
            </span>
          </div>
          <button
            type="button"
            className="btn btn-ghost min-h-8 bg-surface/85 px-2.5 text-xs backdrop-blur"
            onClick={() => setPaused((p) => !p)}
          >
            {paused ? <Play className="h-3.5 w-3.5" /> : <Pause className="h-3.5 w-3.5" />}
            <span>{paused ? "Resume visual" : "Pause visual"}</span>
          </button>
        </div>

        <div className="absolute bottom-3 left-3 right-3 flex flex-wrap items-center justify-between gap-2 text-xs">
          <span className="rounded-md bg-surface/85 px-2.5 py-1 text-muted backdrop-blur">
            Elapsed: <strong className="text-fg">{formatElapsed(elapsedMs)}</strong>
            {etaMs !== null ? ` · Est. remaining: ~${formatElapsed(etaMs)}` : ""}
          </span>
          {error ? (
            <span className="rounded-md bg-danger/15 px-2.5 py-1 font-medium text-danger">{error}</span>
          ) : null}
        </div>
      </div>

      <div className="border-t border-border bg-surface/90 px-3 py-2.5">
        <div className="grid grid-cols-4 gap-1.5 sm:grid-cols-8">
          {STUDIO_STAGES.map((label, idx) => {
            const done = idx < stageIdx;
            const active = idx === stageIdx;
            return (
              <div key={label} className="flex flex-col gap-1">
                <div
                  className={`h-1 rounded-full transition-colors ${
                    done ? "bg-primary" : active ? "bg-primary/70 animate-pulse" : "bg-border"
                  }`}
                />
                <span
                  className={`truncate text-[10px] ${
                    active ? "font-semibold text-primary" : done ? "text-fg" : "text-muted"
                  }`}
                >
                  {label}
                </span>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
