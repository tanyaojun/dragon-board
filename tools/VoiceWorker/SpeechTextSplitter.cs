// 超长语音文本切分（2026-11-15 截断修复）：不再 text[..200] 静默砍尾，按句读边界切成
// ≤MaxChunkLength 的多个 utterance 全量播报。提为 internal static 类以便 VoiceWorker.Tests 覆盖。
internal static class SpeechTextSplitter
{
  internal const int MaxChunkLength = 200;

  internal static IReadOnlyList<string> Split(string? value)
  {
    char[] sentenceBreaks = ['。', '！', '？', ';', '；'];
    char[] clauseBreaks = ['，', '、', ',', ' '];
    var text = string.Join(' ', (value ?? "").Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries)).Trim();
    if (text.Length == 0) return [];
    return text.Length <= MaxChunkLength ? [text] : SplitIntoChunks(text, MaxChunkLength, sentenceBreaks, clauseBreaks);
  }

  private static List<string> SplitIntoChunks(string text, int maxLength, char[] sentenceBreaks, char[] clauseBreaks)
  {
    var chunks = new List<string>();
    var start = 0;
    while (start < text.Length)
    {
      var end = text.Length - start <= maxLength ? text.Length : FindSplitIndex(text, start, maxLength, sentenceBreaks, clauseBreaks);
      var chunk = text[start..end].Trim();
      if (chunk.Length > 0) chunks.Add(chunk);
      start = end;
    }
    return chunks;
  }

  // 在 [start, start+maxLength) 窗口内从后往前找句读边界（句子级优先，退到子句级，
  // 都没有才硬切），返回下一 utterance 的起点。
  private static int FindSplitIndex(string text, int start, int maxLength, char[] sentenceBreaks, char[] clauseBreaks)
  {
    var window = text.Substring(start, maxLength);
    var sentence = window.LastIndexOfAny(sentenceBreaks);
    if (sentence >= 0 && sentence + 1 < maxLength) return start + sentence + 1;
    var clause = window.LastIndexOfAny(clauseBreaks);
    if (clause >= 0 && clause + 1 < maxLength) return start + clause + 1;
    var cut = start + maxLength;
    // 硬切兜底不劈开 UTF-16 代理对（emoji/CJK 扩展 B）：边界落在高代理项上时回退 1 位，
    // 整对让给下一块（评审 C#5）。回退须保持推进，防 maxLength=1 边界死循环。
    if (cut < text.Length && char.IsHighSurrogate(text[cut - 1]) && cut - 1 > start) cut--;
    return cut;
  }
}
