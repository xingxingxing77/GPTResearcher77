import { Client } from "@langchain/langgraph-sdk";
import { task } from '../../config/task';
import { buildLanggraphGraphInput } from '../../helpers/langgraphTaskMemory';

export async function startLanggraphResearch(newQuestion, report_source, langgraphHostUrl, options = {}) {
    // 计划 99：启动前把查询、会话身份和上一轮复用载荷放进图输入，不修改共享配置对象
    const input = buildLanggraphGraphInput(task, {
        query: newQuestion,
        reportSource: report_source,
        researchId: options.researchId,
        sessionId: options.sessionId,
        parentResearchId: options.parentResearchId,
        reusePayload: options.reusePayload,
    });
    const host = langgraphHostUrl;
    
    // Add your Langgraph Cloud Authentication token here
    const authToken = '';

    const client = new Client({
        apiUrl: host,
        defaultHeaders: {
            'Content-Type': 'application/json',
            'X-Api-Key': authToken
        }
    });
  
    // List all assistants
    const assistants = await client.assistants.search({
      metadata: null,
      offset: 0,
      limit: 10,
    });
  
    console.log('assistants: ', assistants);
  
    // We auto-create an assistant for each graph you register in config.
    const agent = assistants[0];
  
    // Start a new thread
    const thread = await client.threads.create();
  
    // Start a streaming run
    const streamResponse = client.runs.stream(
      thread["thread_id"],
      agent["assistant_id"],
      {
        input,
        streamMode: 'values',
      },
    );

    return {streamResponse, host, thread_id: thread["thread_id"]};
}
