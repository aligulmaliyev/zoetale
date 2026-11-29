import { VoiceoverStage } from "@/components/voiceover-stage";

export default async function VoiceoverPage(
  props: PageProps<"/app/projects/[projectId]/voiceover">,
) {
  const { projectId } = await props.params;
  return <VoiceoverStage projectId={projectId} />;
}
