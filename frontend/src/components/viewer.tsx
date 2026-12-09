import { Canvas, useThree } from "@react-three/fiber";
import { OrbitControls } from "@react-three/drei";
import { useEffect, useState } from "react";
import * as THREE from "three";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import type { Material } from "@/lib/studio";
import { formatGlbLoadError } from "@/lib/gpu-flow";
import { useTheme } from "@/lib/theme";

interface StoredMatMeta {
  origMap: THREE.Texture | null;
  origColor: THREE.Color;
  origVertexColors: boolean;
  origRoughness: number;
  origMetalness: number;
}

function StudioEnvironment() {
  const { gl, scene } = useThree();

  useEffect(() => {
    const pmrem = new THREE.PMREMGenerator(gl);
    const envScene = new RoomEnvironment();
    const envTarget = pmrem.fromScene(envScene, 0.04);
    const prevEnv = scene.environment;
    scene.environment = envTarget.texture;
    return () => {
      scene.environment = prevEnv;
      envTarget.dispose();
      envScene.dispose();
      pmrem.dispose();
    };
  }, [gl, scene]);

  return null;
}

function buildConfidenceColorAttr(vertexCount: number, confidenceData: Float32Array): THREE.Float32BufferAttribute {
  const colors = new Float32Array(vertexCount * 3);
  for (let i = 0; i < vertexCount; i++) {
    const c = confidenceData[Math.min(i, confidenceData.length - 1)] ?? 0;
    if (c >= 0.5) {
      // Observed surface (teal)
      colors[i * 3] = 0.15;
      colors[i * 3 + 1] = 0.78;
      colors[i * 3 + 2] = 0.72;
    } else {
      // AI-inferred unseen surface (pale amber)
      colors[i * 3] = 0.92;
      colors[i * 3 + 1] = 0.84;
      colors[i * 3 + 2] = 0.68;
    }
  }
  return new THREE.Float32BufferAttribute(colors, 3);
}

function GlbScene({
  glbData,
  material,
  confidenceOverlay,
  confidenceData,
  onError,
}: {
  glbData: ArrayBuffer;
  material: Material;
  confidenceOverlay: boolean;
  confidenceData?: Float32Array | null;
  onError: (message: string) => void;
}) {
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
          const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
          const normalized = mats.map((m) => {
            if (
              m instanceof THREE.MeshStandardMaterial ||
              m instanceof THREE.MeshPhysicalMaterial ||
              m instanceof THREE.MeshBasicMaterial
            ) {
              if (hasVertexColors) {
                m.vertexColors = true;
              }
              return m;
            }
            return new THREE.MeshStandardMaterial({
              color: hasVertexColors ? "#ffffff" : "#d6d3d1",
              vertexColors: hasVertexColors,
              roughness: 0.55,
              metalness: 0.08,
            });
          });
          obj.material = Array.isArray(obj.material) ? normalized : normalized[0];

          const meta: StoredMatMeta[] = normalized.map((m) => {
            const std = m as THREE.MeshStandardMaterial;
            if (std.map) {
              std.map.colorSpace = THREE.SRGBColorSpace;
              std.map.needsUpdate = true;
            }
            return {
              origMap: std.map ?? null,
              origColor: m.color ? m.color.clone() : new THREE.Color("#ffffff"),
              origVertexColors: Boolean(m.vertexColors),
              origRoughness: typeof std.roughness === "number" ? std.roughness : 0.55,
              origMetalness: typeof std.metalness === "number" ? std.metalness : 0.08,
            };
          });
          obj.userData.__nexorraOrig = {
            attrColor: obj.geometry?.attributes?.color ? obj.geometry.attributes.color.clone() : null,
            mats: meta,
          };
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

  useEffect(() => {
    if (!scene) return;
    const isDefaultTint = material.tint.toLowerCase() === "#d6d3d1";
    const isDefaultRoughness = Math.abs(material.roughness - 0.55) < 1e-4;
    const isDefaultMetalness = Math.abs(material.metalness - 0.08) < 1e-4;
    const showConfidence = Boolean(confidenceOverlay && confidenceData && confidenceData.length > 0);

    scene.traverse((obj) => {
      if (!(obj instanceof THREE.Mesh)) return;
      const stored = obj.userData.__nexorraOrig as
        | { attrColor: THREE.BufferAttribute | null; mats: StoredMatMeta[] }
        | undefined;
      if (!stored) return;

      const vertexCount = obj.geometry?.attributes?.position?.count ?? 0;
      if (showConfidence && confidenceData && vertexCount > 0) {
        obj.geometry.setAttribute("color", buildConfidenceColorAttr(vertexCount, confidenceData));
      } else if (stored.attrColor) {
        obj.geometry.setAttribute("color", stored.attrColor.clone());
      } else if (obj.geometry?.attributes?.color) {
        obj.geometry.deleteAttribute("color");
      }

      const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
      mats.forEach((m, idx) => {
        const meta = stored.mats[idx] ?? stored.mats[0];
        if (!meta) return;
        if (m instanceof THREE.MeshStandardMaterial || m instanceof THREE.MeshPhysicalMaterial) {
          m.roughness = (meta.origMap && isDefaultRoughness) ? meta.origRoughness : material.roughness;
          m.metalness = (meta.origMap && isDefaultMetalness) ? meta.origMetalness : material.metalness;
        }
        if (showConfidence) {
          if ("map" in m) (m as THREE.MeshStandardMaterial).map = null;
          m.vertexColors = true;
          m.color.set("#ffffff");
        } else {
          if ("map" in m) (m as THREE.MeshStandardMaterial).map = meta.origMap;
          m.vertexColors = meta.origVertexColors;
          if (meta.origMap || meta.origVertexColors) {
            m.color.copy(isDefaultTint ? meta.origColor : new THREE.Color(material.tint));
          } else {
            m.color.set(material.tint);
          }
        }
        m.needsUpdate = true;
      });
    });
  }, [scene, material, confidenceOverlay, confidenceData]);

  return scene ? <primitive object={scene} /> : null;
}

export function ModelViewer({
  glbData,
  material,
  confidenceOverlay,
  confidenceData,
}: {
  glbData?: ArrayBuffer | null;
  material: Material;
  confidenceOverlay: boolean;
  confidenceData?: Float32Array | null;
}) {
  const { resolvedTheme } = useTheme();
  const viewerBg = resolvedTheme === "dark" ? "#0e0e12" : "#eef2f6";
  const [loadError, setLoadError] = useState<string | null>(null);

  useEffect(() => {
    setLoadError(null);
  }, [glbData]);

  return (
    <div className="relative h-full w-full">
      <Canvas
        camera={{ position: [2.2, 1.2, 2.4], fov: 42 }}
        dpr={[1, 2]}
        gl={{ antialias: true, toneMapping: THREE.ACESFilmicToneMapping, toneMappingExposure: 1.05 }}
      >
        <color attach="background" args={[viewerBg]} />
        <StudioEnvironment />
        <ambientLight intensity={0.45} />
        <directionalLight position={[3, 4, 2]} intensity={1.3} />
        <directionalLight position={[-2, 1, -2]} intensity={0.45} />
        {glbData ? (
          <GlbScene
            glbData={glbData}
            material={material}
            confidenceOverlay={confidenceOverlay}
            confidenceData={confidenceData}
            onError={setLoadError}
          />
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
