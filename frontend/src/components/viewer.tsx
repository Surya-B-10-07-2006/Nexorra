import { Canvas } from "@react-three/fiber";
import { OrbitControls } from "@react-three/drei";
import { useEffect, useMemo, useState } from "react";
import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import type { MeshData, Material } from "@/lib/studio";
import { formatGlbLoadError, shouldRenderBrowserEstimate } from "@/lib/gpu-flow";
import { useTheme } from "@/lib/theme";

function GlbScene({ glbData, onError }: { glbData: ArrayBuffer; onError: (message: string) => void }) {
  const [scene, setScene] = useState<THREE.Group | null>(null);

  useEffect(() => {
    let cancelled = false;
    const loader = new GLTFLoader();
    loader.parse(
      glbData.slice(0),
      "",
      (gltf) => {
        if (cancelled) return;
        const root = gltf.scene;
        root.traverse((obj) => {
          if (!(obj instanceof THREE.Mesh)) return;
          const hasVertexColors = Boolean(obj.geometry?.attributes?.color);
          if (hasVertexColors) {
            const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
            const updated = mats.map((m) => {
              if (
                m instanceof THREE.MeshStandardMaterial ||
                m instanceof THREE.MeshBasicMaterial ||
                m instanceof THREE.MeshPhysicalMaterial
              ) {
                m.vertexColors = true;
                m.color.set("#ffffff");
                m.needsUpdate = true;
                return m;
              }
              return new THREE.MeshStandardMaterial({
                color: "#ffffff",
                vertexColors: true,
                roughness: 0.55,
                metalness: 0.08,
              });
            });
            obj.material = Array.isArray(obj.material) ? updated : updated[0];
          } else {
            const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
            const hasTexture = mats.some((m) => Boolean((m as THREE.MeshStandardMaterial)?.map));
            if (!hasTexture) {
              obj.material = new THREE.MeshStandardMaterial({
                color: "#d6d3d1",
                vertexColors: false,
                roughness: 0.55,
                metalness: 0.08,
              });
            }
          }
        });
        const box = new THREE.Box3().setFromObject(root);
        const size = new THREE.Vector3();
        const center = new THREE.Vector3();
        box.getSize(size);
        box.getCenter(center);
        const maxDim = Math.max(size.x, size.y, size.z) || 1;
        const scale = 1.6 / maxDim;
        root.position.sub(center);
        root.scale.multiplyScalar(scale);
        setScene(root);
      },
      (err) => {
        if (cancelled) return;
        console.error("Failed to parse GLB:", err);
        onError(formatGlbLoadError(err));
      },
    );
    return () => {
      cancelled = true;
    };
  }, [glbData, onError]);

  return scene ? <primitive object={scene} /> : null;
}

export function ModelViewer({
  mesh,
  glbData,
  material,
  ghost,
  confidenceOverlay,
}: {
  mesh?: MeshData | null;
  glbData?: ArrayBuffer | null;
  material: Material;
  ghost: number;
  confidenceOverlay: boolean;
}) {
  const { resolvedTheme } = useTheme();
  const viewerBg = resolvedTheme === "dark" ? "#0e0e12" : "#eef2f6";
  const [loadError, setLoadError] = useState<string | null>(null);

  useEffect(() => {
    setLoadError(null);
  }, [glbData]);

  const geometry = useMemo(() => {
    if (!mesh) return null;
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
    return geometry ? geometry.clone() : null;
  }, [geometry]);

  return (
    <div className="relative h-full w-full">
      <Canvas camera={{ position: [2.2, 1.2, 2.4], fov: 42 }} dpr={[1, 2]} gl={{ antialias: true }}>
        <color attach="background" args={[viewerBg]} />
        <ambientLight intensity={0.45} />
        <directionalLight position={[3, 4, 2]} intensity={1.3} />
        <directionalLight position={[-2, 1, -2]} intensity={0.35} />
        {glbData ? (
          <GlbScene glbData={glbData} onError={setLoadError} />
        ) : shouldRenderBrowserEstimate(glbData, Boolean(observed && geometry)) && observed && geometry ? (
          <>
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
          </>
        ) : null}
        <OrbitControls enablePan makeDefault />
      </Canvas>
      {loadError ? (
        <div
          role="alert"
          className="absolute inset-0 flex items-center justify-center bg-bg/85 p-6 text-center text-sm text-danger"
        >
          {loadError}
        </div>
      ) : null}
    </div>
  );
}
