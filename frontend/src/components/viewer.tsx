import { Canvas } from "@react-three/fiber";
import { OrbitControls } from "@react-three/drei";
import { useMemo } from "react";
import * as THREE from "three";
import type { MeshData, Material } from "@/lib/studio";

export function ModelViewer({
  mesh,
  material,
  ghost,
  confidenceOverlay,
}: {
  mesh: MeshData;
  material: Material;
  ghost: number;
  confidenceOverlay: boolean;
}) {
  const geometry = useMemo(() => {
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.Float32BufferAttribute(mesh.positions, 3));
    geo.setIndex(mesh.indices);
    const colors = new Float32Array(mesh.confidence.length * 3);
    mesh.confidence.forEach((c, i) => {
      colors[i * 3] = confidenceOverlay ? 0.15 + (1 - c) * 0.85 : 1;
      colors[i * 3 + 1] = confidenceOverlay ? 0.55 + c * 0.35 : 1;
      colors[i * 3 + 2] = confidenceOverlay ? 0.45 + c * 0.2 : 1;
    });
    geo.setAttribute("color", new THREE.Float32BufferAttribute(colors, 3));
    geo.computeVertexNormals();
    return geo;
  }, [mesh, confidenceOverlay]);

  const observed = useMemo(() => {
    const g = geometry.clone();
    return g;
  }, [geometry]);

  return (
    <Canvas camera={{ position: [2.2, 1.2, 2.4], fov: 42 }} dpr={[1, 2]} gl={{ antialias: true }}>
      <color attach="background" args={["#0e0e12"]} />
      <ambientLight intensity={0.45} />
      <directionalLight position={[3, 4, 2]} intensity={1.3} />
      <directionalLight position={[-2, 1, -2]} intensity={0.35} />
      <mesh geometry={observed}>
        <meshStandardMaterial
          color={confidenceOverlay ? "#ffffff" : material.tint}
          vertexColors={confidenceOverlay}
          roughness={material.roughness}
          metalness={material.metalness}
        />
      </mesh>
      <mesh geometry={geometry} scale={1.012}>
        <meshStandardMaterial
          color="#5eead4"
          transparent
          opacity={0.08 + ghost * 0.42}
          roughness={0.25}
          metalness={0.05}
          depthWrite={false}
        />
      </mesh>
      <OrbitControls enablePan makeDefault />
    </Canvas>
  );
}
