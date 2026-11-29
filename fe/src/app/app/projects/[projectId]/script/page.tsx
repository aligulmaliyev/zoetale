import { ScriptStage } from "@/components/script-stage";

export default async function ScriptPage(props: PageProps<"/app/projects/[projectId]/script">) {
  const { projectId } = await props.params;
  return <ScriptStage projectId={projectId} />;
}
