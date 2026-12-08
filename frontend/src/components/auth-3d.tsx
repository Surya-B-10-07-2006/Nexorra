import { Canvas, useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";
import { usePrefersReducedMotion } from "@/components/reveal";
import { useTheme } from "@/lib/theme";

function FloatingCluster() {
  const groupRef = useRef<THREE.Group>(null);
  const pointsRef = useRef<THREE.Points>(null);
  const timerRef = useRef<THREE.Timer | null>(null);
  if (!timerRef.current) timerRef.current = new THREE.Timer();
  const reducedMotion = usePrefersReducedMotion();
  const { resolvedTheme } = useTheme();
  const accent = resolvedTheme === "dark" ? "#2dd4bf" : "#0d9488";
  const meshColor = resolvedTheme === "dark" ? "#d4d4d8" : "#334155";

  const particlePositions = useMemo(() => {
    const count = 140;
    const arr = new Float32Array(count * 3);
    for (let i = 0; i < count; i++) {
      const angle = (i / count) * Math.PI * 6;
      const radius = 1.6 + ((i * 17) % 10) * 0.14;
      arr[i * 3] = Math.cos(angle) * radius;
      arr[i * 3 + 1] = (((i * 23) % 20) - 10) * 0.16;
      arr[i * 3 + 2] = Math.sin(angle) * radius;
    }
    return arr;
  }, []);

  useFrame((_, delta) => {
    if (reducedMotion) return;
    const timer = timerRef.current!;
    timer.update();
    const elapsed = timer.getElapsed();
    if (groupRef.current) {
      groupRef.current.rotation.y += delta * 0.25;
      groupRef.current.rotation.x = Math.sin(elapsed * 0.4) * 0.18;
      groupRef.current.position.y = Math.sin(elapsed * 0.7) * 0.08;
    }
    if (pointsRef.current) {
      pointsRef.current.rotation.y -= delta * 0.08;
    }
  });

  return (
    <>
      <group ref={groupRef}>
        <mesh>
          <torusKnotGeometry args={[0.82, 0.24, 128, 24]} />
          <meshStandardMaterial color={meshColor} roughness={0.32} metalness={0.35} />
        </mesh>
        <mesh scale={1.06}>
          <torusKnotGeometry args={[0.82, 0.24, 64, 12]} />
          <meshStandardMaterial color={accent} wireframe transparent opacity={0.3} />
        </mesh>
      </group>
      <points ref={pointsRef}>
        <bufferGeometry>
          <bufferAttribute attach="attributes-position" args={[particlePositions, 3]} />
        </bufferGeometry>
        <pointsMaterial size={0.04} color={accent} transparent opacity={0.75} sizeAttenuation />
      </points>
    </>
  );
}

export function Auth3DScene() {
  const { resolvedTheme } = useTheme();
  const bg = resolvedTheme === "dark" ? "#0e0e12" : "#eef2f6";

  return (
    <Canvas camera={{ position: [0, 0.2, 4.4], fov: 44 }} dpr={[1, 2]} gl={{ antialias: true }}>
      <color attach="background" args={[bg]} />
      <ambientLight intensity={0.65} />
      <directionalLight position={[4, 4, 4]} intensity={1.4} />
      <directionalLight position={[-3, -2, -3]} intensity={0.5} color="#2dd4bf" />
      <FloatingCluster />
    </Canvas>
  );
}
