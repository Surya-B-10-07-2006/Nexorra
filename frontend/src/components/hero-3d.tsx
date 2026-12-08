import { Canvas, useFrame } from "@react-three/fiber";
import { useRef } from "react";
import type { Group } from "three";
import { usePrefersReducedMotion } from "@/components/reveal";
import { useTheme } from "@/lib/theme";

function InteractiveMesh({ pointer }: { pointer: { x: number; y: number } }) {
  const groupRef = useRef<Group>(null);
  const reducedMotion = usePrefersReducedMotion();
  const { resolvedTheme } = useTheme();
  const accent = resolvedTheme === "dark" ? "#2dd4bf" : "#0d9488";
  const coreColor = resolvedTheme === "dark" ? "#e4e4e7" : "#334155";

  useFrame((_, delta) => {
    const g = groupRef.current;
    if (!g) return;
    if (reducedMotion) {
      g.rotation.y = pointer.x * 0.35;
      g.rotation.x = pointer.y * 0.25;
      return;
    }
    const targetY = pointer.x * 0.65;
    const targetX = pointer.y * 0.4;
    g.rotation.y += (targetY - g.rotation.y) * Math.min(1, delta * 4) + delta * 0.22;
    g.rotation.x += (targetX - g.rotation.x) * Math.min(1, delta * 4);
  });

  return (
    <group ref={groupRef}>
      {/* Core placeholder sculpted mesh */}
      <mesh>
        <icosahedronGeometry args={[1.05, 1]} />
        <meshStandardMaterial color={coreColor} roughness={0.35} metalness={0.25} flatShading />
      </mesh>
      {/* Translucent inferred-surface shell */}
      <mesh scale={1.12}>
        <icosahedronGeometry args={[1.05, 1]} />
        <meshStandardMaterial color={accent} wireframe transparent opacity={0.42} />
      </mesh>
      {/* Subtle orbital ring */}
      <mesh rotation={[Math.PI / 2.4, 0.25, 0]}>
        <torusGeometry args={[1.52, 0.018, 12, 72]} />
        <meshStandardMaterial color={accent} transparent opacity={0.55} roughness={0.2} metalness={0.6} />
      </mesh>
    </group>
  );
}

export function Hero3DScene({ pointer }: { pointer: { x: number; y: number } }) {
  const { resolvedTheme } = useTheme();
  const bg = resolvedTheme === "dark" ? "#0e0e12" : "#eef2f6";

  return (
    <Canvas camera={{ position: [0, 0.2, 4.1], fov: 42 }} dpr={[1, 2]} gl={{ antialias: true }}>
      <color attach="background" args={[bg]} />
      <ambientLight intensity={0.65} />
      <directionalLight position={[4, 5, 3]} intensity={1.4} />
      <directionalLight position={[-3, -2, -2]} intensity={0.45} color="#2dd4bf" />
      <InteractiveMesh pointer={pointer} />
    </Canvas>
  );
}
